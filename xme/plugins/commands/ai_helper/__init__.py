import argparse
import asyncio
import inspect
import re
import time

import config
from nonebot import CommandSession

from traceback import format_exc
from xme.plugins.commands.ai_helper import history
from xme.xmetools.plugintools import on_command
from xme.xmetools.doctools import CommandDoc, shell_like_usage, read_doc_md
from xme.xmetools.bottools import XmeArgumentParser
from xme.xmetools.msgtools import (CMD_END, aget_arg, aget_arg_with_retry,
                                   is_text_can_send, send_session_msg, send_to_user)
from xme.xmetools.texttools import get_images_from_message, image_placeholder
from xme.xmetools.jsontools import read_from_path
from xme.xmetools.timetools import get_time_now, secs_to_ymdh
from character import get_message, get_character_item, character_format
from xme.plugins.commands.xme_user.classes import user as u

from .agent import (AIHelper, ai_logger, load_snapshot, clear_snapshot, build_user_content,
                    estimate_context_tokens, media_hint, replace_media_markers)
from .session import (AISession, allows_auto_model, current_storage, enable_normal_insert,
                      set_user_model, user_model, user_model_setting)
from .llm import registry
from . import constants, pro, share, aistop, credits, window
from .credits import ai_credits_left
from .constants import INPUT_MAX_LENGTH, LLM_MODELS, __plugin_name__, MAX_TOOL_CALL_TIMES, COMPRESS_TRIGGER_RATIO, CONTEXT_LIMIT_DEFAULT
from .commands import (adjust_credits, clear_history, clear_all_sessions, list_sessions,
                       name_session, new_session, switch_session, toggle_pro_user)
from .share_commands import (
    join_session,
    kick_member,
    leave_shared_session,
    rev_requests,
    session_history,
    session_info,
    share_session,
    toggle_insert,
)


# 运行中会话的登记表见 window 模块（含发起窗口、是否为共享会话与插入信息）

# 用户可用指令（通过 /ai -c <指令> 使用）
cmds = {
    "new": {
        "content": new_session,
        "args": "",
        "desc": "创建并切换到新会话",
    },
    "list": {
        "content": list_sessions,
        "args": "",
        "desc": "查看所有 AI 会话列表（含序号）",
    },
    "name": {
        "content": name_session,
        "args": "<会话序号> (名称)",
        "desc": "重命名会话，不填写会话序号则命名当前会话",
    },
    "clear": {
        "content": clear_history,
        "args": "<会话序号>",
        "desc": "清空当前会话；指定序号删除指定会话（默认会话不可删除）",
    },
    "clear-all": {
        "content": clear_all_sessions,
        "args": "",
        "desc": "删除所有会话（需回复 y 确认）",
    },
    "swi": {
        "content": switch_session,
        "args": "(会话序号)",
        "desc": "切换到指定序号的会话（a 开头为共享会话，如 a1）",
    },
    "share": {
        "content": share_session,
        "args": "<普通会话序号>",
        "desc": "创建共享会话（带序号则复制该会话内容，否则新建空白会话），创建后自动切换",
    },
    "join": {
        "content": join_session,
        "args": "(共享会话码)",
        "desc": "请求加入共享会话，等待群主审批",
    },
    "rev": {
        "content": rev_requests,
        "args": "<用户序号> <apr/rej/block>",
        "desc": "查看/处理共享会话的加入请求（群主专用，不填任何参数为查看请求列表）",
    },
    "info": {
        "content": session_info,
        "args": "",
        "desc": "查看当前会话信息（共享会话含带序号的成员列表）",
    },
    "kick": {
        "content": kick_member,
        "args": "(成员序号)",
        "desc": "把成员踢出当前共享会话（群主专用）",
    },
    "leave": {
        "content": leave_shared_session,
        "args": "",
        "desc": "退出当前共享会话（群主不可退出）",
    },
    "ins": {
        "content": toggle_insert,
        "args": "",
        "desc": "开关共享会话的插入模式（群主专用，开启后成员可在对话进行中插入消息）",
    },
    "credits": {
        "content": adjust_credits,
        "args": "(qq) (±数值)",
        "desc": "查看/调整用户自存 credits（超管专用；无 qq 查看自己，无数值仅查看）",
    },
    "pro": {
        "content": toggle_pro_user,
        "args": "(qq号或@用户)",
        "desc": "查看/切换高级模型白名单（超管专用；不带参数列出受控模型与白名单用户）",
    },
    "history": {
        "content": session_history,
        "args": "",
        "desc": "查看当前会话的聊天记录（合并转发，仅最近 30 条）",
    },
}


def get_command_list():
    cmd_list_str = "当前指令参数列表：\n"
    for k, v in cmds.items():
        cmd_list_str += f"\t{k} {v['args']}: {v['desc']}\n"
    cmd_list_str += "指令示例：\n\"/ai -c join AI0000\" 代表申请加入群号为 AI0000 的共享会话\n\"/ai -c clear\" 代表清除当前会话历史记录"
    return cmd_list_str

async def safe_get_images(bot, text):
    """取消息里的图片，失败时降级为"没有图片"（避免 bot.get_image 异常中断整条指令）。"""
    try:
        return await get_images_from_message(bot, text)
    except Exception as ex:
        ai_logger.warning(f"提取消息中的图片失败（按无图处理）：{type(ex).__name__}: {ex}")
        return [], []


def auto_model_list() -> str:
    """auto（按话题自动选择）的类别 → 模型映射文案，供切换回执展示。"""
    return "、".join(f"{cat}→{alias}" for cat, alias in
                     (constants.LLM_TOPIC_ROUTING or {}).items())


def get_model_list():
    """模型列表文案（别名 / 简介 / 计费倍率），供帮助与报错提示展示。"""
    pro_models = set(pro.pro_models())
    return "auto:\t(默认)自动选择合适的非 pro 模型\n" + "\n".join(
        f"{n}:\t{m.get('description', '')}（计费 x{m.get('credit_multiplier', 1)} 缓存 x{m.get('cache_credit_ratio', 0.25)}）"
        + ("(pro)" if n in pro_models else "")
        for n, m in LLM_MODELS.items()
    )

async def ask_resume_model(session: CommandSession, user: u.User, model: str) -> str | None:
    """恢复会话的原模型不可用时，请用户回复一个可用模型名。

    最多问 RESUME_MODEL_ATTEMPTS 次、总等待不超过 RESUME_MODEL_TIMEOUT 秒；
    拿到合法别名即返回，超时或始终不合法返回 None（调用方回落默认模型）。
    """
    allowed = pro.allowed_aliases(user.id)

    def _normalize(reply: str) -> str:
        """去掉首尾空白与用户可能带的引号（复制模型名时常见）。"""
        return (reply or "").strip().strip("\"'")

    picked = await aget_arg_with_retry(
        session,
        prompt=get_message("plugins", __plugin_name__, "resume_model_unavailable",
                           model=model, models="、".join(allowed),
                           timeout=int(constants.RESUME_MODEL_TIMEOUT)),
        is_valid=lambda reply: _normalize(reply) in allowed,
        attempts=int(constants.RESUME_MODEL_ATTEMPTS),
        timeout_secs=float(constants.RESUME_MODEL_TIMEOUT),
        retry_prompt=get_message("plugins", __plugin_name__, "resume_model_invalid",
                                 models="、".join(allowed)))
    return _normalize(picked) if picked is not None else None


async def parse_control(session: CommandSession, text: str, user: u.User) -> str:
    cmd_name, args = text.split(" ")[0], text.split(" ")[1:]
    async def parse_func(*_, **__):
        return f"没有这个指令 \"{cmd_name}\" 哦"
    cmd = cmds.get(cmd_name, None)
    if cmd is not None:
        parse_func = cmd["content"]
    # 命令函数统一签名 (session, user, args=None)；可能是异步的（如 clear-all 需要 aget_arg 等待用户确认）
    result = parse_func(session=session, user=user, args=args)
    if inspect.iscoroutine(result):
        result = await result
    if result is CMD_END:
        return CMD_END
    return result


arg_usage = shell_like_usage("OPTION", [
    {
        "name": "help",
        "abbr": "h",
        "desc": "查看帮助"
    },
    {
        "name": "continue",
        "abbr": "C",
        "desc": "恢复上次异常中断的会话，保留之前的全部用户输入/思考/工具结果并继续未完成的对话"
    },
    {
        "name": "raw",
        "abbr": "r",
        "desc": "会把之后的文本全都解析为单纯的文本，如果你在发东西给 ai 的时候出现了 \"指令执行的参数有问题哦\" 的问题，可以试试在发送的内容前加上 -r 哦"
    },
    {
        "name": "model",
        "abbr": "m",
        "desc": (f"指定模型：只发 \"/ai -m 模型\" 会把该模型设为你之后默认使用的模型；"
                 f"\"/ai -m 模型 对话内容\" 则只在这次对话临时用它。"
                 f"也可以填 auto（按话题自动选择模型）。模型列表：\n{get_model_list()}")
    },
    {
        "name": "ctrl",
        "abbr": "c",
        "desc": f"只需要在任意地方输入 -c 即可将原本输入给 AI 的内容变为指令\n{get_command_list()}"
    }
])

alias = constants.COMMAND_ALIAS
__plugin_usage__ = CommandDoc(
    name=__plugin_name__,
    desc=get_message("plugins", __plugin_name__, 'desc'),
    introduction=get_message("plugins", __plugin_name__, 'introduction'),
    usage=f'(对话内容) [OPTION]\n{arg_usage}',
    permissions=[],
    alias=alias
)

def extract_text(raw: str) -> str:
    # -r 后面的全部内容直接作为原始文本
    match = re.search(r"(?:^|\s)-r(?:\s|$)", raw)
    if match:
        return raw[match.end():].strip()
    # 没有 -r，剥离开头的普通选项（容忍前导空白：命令参数常带一个空格）
    raw = raw.lstrip()
    raw = re.sub(r"^(?:-c|--ctrl)\s*", "", raw)
    raw = re.sub(r"^(?:-m|--model)\s+\S+\s*", "", raw)
    return raw.strip()

@on_command(__plugin_name__, aliases=alias, only_to_me=False, shell_like=True, permission=lambda _: True)
@u.using_user(save_data=False)
async def _(session: CommandSession, user: u.User):
    superuser_mode = False

    # 每周免费额度 + 自存 credits 双余额：总余额 ≤0 且非超管才拒绝
    if ai_credits_left(user) <= 0 and user.id not in config.SUPERUSERS:
        await send_session_msg(session, get_message("plugins", __plugin_name__, 'limited'))
        return False
    # 如果有 session 在运行（登记含发起窗口，见 window 模块）
    running_turn = window.get(user.id)
    if running_turn is not None:
        if session.current_arg_text.strip() in ("stop", "aistop"):
            if not aistop.request_stop(session.event.group_id, user.id):
                # 对话不在当前窗口：无法从这里中断，给出定位信息
                await send_session_msg(session, await window.other_window_reply(
                    shared=running_turn.shared, group_id=running_turn.group_id))
            return False
        # 实时查询插入模式（不用登记快照：会话名可能已被 AI 改，开关也可能刚切换）
        if not (running_turn.ready
                and aistop.insert_enabled_now_for(running_turn.group_id, user.id)):
            # 会话刚登记未就绪 / 未开启插入模式：维持原有拒绝
            await send_session_msg(session, get_message("plugins", __plugin_name__, "ai_session_on"))
            return False
        # 进行中的对话开启了插入模式：本条消息将并入其上下文（窗口校验在插入判定处）
        pending_insert = running_turn
    else:
        pending_insert = None

    from . import llm
    available_models = llm.registry.list_model_aliases()
    # current_arg 带 CQ 码（图片等）；current_arg_text 会把 CQ 整个剥掉导致图片丢失
    raw = str(session.current_arg)
    # /ai -m（只给了选项、没给模型名）→ 列出可用模型与当前默认（在 argparse 报错前拦截）
    if re.fullmatch(r"(?:-m|--model)", raw.strip()):
        setting = user_model_setting(user)
        current = "auto（按话题自动选择）" if setting == constants.LLM_AUTO_MODEL_ALIAS else user_model(user)
        return await send_session_msg(session, get_message(
            "plugins", __plugin_name__, "model_list",
            models=get_model_list(), current=current))
    parser = XmeArgumentParser(session=session, usage=arg_usage)
    parser.exit_mssage = get_message("plugins", __plugin_name__, "shell_error")
    parser.add_argument('-c', '--ctrl', action='store_true', default=False)
    parser.add_argument('-C','--continue', dest='resume', action='store_true', default=False)
    parser.add_argument('-m', '--model', type=str)
    parser.add_argument("-r", nargs=argparse.REMAINDER)
    parser.add_argument('text', nargs='*')
    args = parser.parse_args(session.argv)
    # text = ' '.join(args.r or args.text).strip()
    text = extract_text(raw)
    # 输入风控
    moderation_result = await is_text_can_send(session, text, 4)
    can_send = moderation_result["result"]
    reason = moderation_result["reason"]
    if not can_send:
        await send_session_msg(session, get_message("config", "moderation_danger_input", reason=reason))
        return False
    # ---------
    if args.ctrl and text and len(text) <= INPUT_MAX_LENGTH:
        control = await parse_control(session, text, user)
        if control is CMD_END:
            return False
        await send_session_msg(session, control)
        return False
    # /ai -m <模型> 且没有对话内容：把该模型设为用户的默认模型（持久化，之后 /ai 都用它）
    if args.model and not text:
        if args.model != constants.LLM_AUTO_MODEL_ALIAS:
            denied = pro.check_spec(user.id, args.model)
            if denied is not None:
                return await send_session_msg(session, get_message(
                    "plugins", __plugin_name__, denied, model=args.model,
                    models="、".join([f'"{i}"' for i in available_models])))
        set_user_model(user, args.model)
        # auto：存的是"按话题自动选择"这一策略，回执文案单独给
        key = 'model_saved_auto' if args.model == constants.LLM_AUTO_MODEL_ALIAS else 'model_saved'
        return await send_session_msg(session, get_message(
            "plugins", __plugin_name__, key, model=args.model,
            models=auto_model_list()))
    if not text:
        await send_session_msg(session, get_message("plugins", __plugin_name__, 'no_arg'))
        return False
    if len(text) > INPUT_MAX_LENGTH:
        await send_session_msg(session, get_message("plugins", __plugin_name__, 'too_long', count=INPUT_MAX_LENGTH))
        return False

    # 自己进行中的对话开启了插入模式：仅发起该对话的窗口可插入，跨窗口一律拒绝
    if pending_insert is not None:
        if not window.same_chat(pending_insert.group_id, session.event.group_id):
            # 别的聊天发来的消息不属于那段对话的上下文：不入队，按会话类型给提示
            await send_session_msg(session, await window.other_window_reply(
                shared=pending_insert.shared, group_id=pending_insert.group_id))
            return False
        # 与首次调用同源：nonebot1 会把该消息经会话 arg 通道交给运行中的 agent 插入，
        # 指令路径不再入队，避免同一句话被插入两次（nonebot1 双投递规避）
        return False

    # 指定 -m 为临时使用（不落库）；未指定则用该用户的默认模型
    # 模型：-m <模型> 临时指定；-m auto 或用户默认设为 auto → 走话题路由（基线用默认别名）
    auto_requested = args.model == constants.LLM_AUTO_MODEL_ALIAS
    model = args.model or user_model(user)
    if auto_requested:
        model = llm.registry.default_alias()
    else:
        # 兜底再校验一次（user_model 已按权限回落过；显式 -m 时这里才是主校验点）
        denied = pro.check_spec(user.id, model)
        if denied is not None:
            return await send_session_msg(session, get_message(
                "plugins", __plugin_name__, denied, model=model,
                models="、".join([f'"{i}"' for i in available_models])))
    # 检测上次异常中断的会话快照：三选项（1 原样继续 / 2 继续并带入当前消息 / 3 取消）
    resume_data = None
    if not args.resume and text:
        snap = load_snapshot(session.event.user_id)
        if snap:
            confirm = await aget_arg(
                session,
                prompt=get_message("plugins", __plugin_name__, "resume_ask",
                                   count=len(snap.get("messages") or []), time=snap.get("time", "")),
                rules=lambda r: True,
                max_times=1,
            )
            if confirm is CMD_END:
                return CMD_END
            choice = (confirm or "").strip().translate(str.maketrans("１２３", "123"))
            if choice.startswith("2"):
                # 继续并把本条新消息（含图片）并入恢复的上下文
                image_objects, cq_matches = await safe_get_images(session.bot, text)
                image_urls = [x["file"] for x in image_objects]
                # 恢复用的模型能否直接看图：看不了就不附媒体，改成直链 + 提示它用工具查看
                snap_entry = registry.model_by_name(snap.get("model") or "") or {}
                can_see_image = bool(snap_entry.get("vision"))
                new_text = text
                if can_see_image:
                    for image_cq in cq_matches:
                        new_text = new_text.replace(image_cq, image_placeholder(image_cq))
                else:
                    new_text = replace_media_markers(new_text, cq_matches, image_urls)
                # 文件段处理同插入通道：bot 发出文件的预览回显剔除，用户文件转占位
                new_text = aistop.strip_file_cq(session.event.user_id, new_text)
                if new_text is None and not image_urls:
                    resume_data = snap  # 纯文件回显：原样恢复，不并入本条
                else:
                    attach = list(image_urls) if can_see_image else []
                    merge_text = new_text or ""
                    if image_urls and not can_see_image:
                        merge_text += f"\n{media_hint(['view_image'])}"
                    snap["messages"].append({"role": "user", "content": build_user_content(merge_text, attach)})
                    snap["asks"] = (snap.get("asks") or []) + [
                        {"user_id": user.id, "text": new_text or "", "image_urls": image_urls}]
                    resume_data = snap
            elif choice.startswith("1"):
                resume_data = snap  # 原样恢复，当前消息不带入
            else:
                clear_snapshot(user.id)  # 3 或无效输入：丢弃快照，按新对话处理
            if resume_data:
                # 恢复确认作为独立消息即时发出，不再附带在最终回答前
                await send_session_msg(session, get_message(
                    "plugins", __plugin_name__, "resume_prefix",
                    count=len(snap.get("messages") or [])))
    # /ai --continue：显式恢复上次异常中断的会话（快照含全部用户输入/思考/工具结果/插入）
    if args.resume:
        resume_data = load_snapshot(session.event.user_id)
        if not resume_data:
            await send_session_msg(session, get_message("plugins", __plugin_name__, 'no_resume'))
            return False
        # 恢复确认作为独立消息即时发出（与 resume_ask 确认流程一致）
        await send_session_msg(session, get_message(
            "plugins", __plugin_name__, "resume_prefix",
            count=len(resume_data.get("messages") or [])))
    if resume_data:
        # 快照里的模型若对这名用户受限（高级模型/自由指定形式）：请他挑一个可用模型再继续
        snapshot_model = resume_data.get("model_alias") or ""
        if pro.spec_restricted(user.id, snapshot_model):
            chosen = await ask_resume_model(session, user, snapshot_model)
            resume_data["model_alias"] = chosen or llm.registry.default_alias()
            ai_logger.info(
                f"恢复会话的模型 {snapshot_model!r} 无权限，改用 {resume_data['model_alias']!r}")
    if resume_data:
        shared_session = share.SharedSession(resume_data["shared_code"]) if resume_data.get("shared_code") else None
        ai_session = resume_data.get("ai_session") or history.DEFAULT_SESSION
        storage = shared_session if shared_session is not None else AISession(session.event.user_id, ai_session)
    else:
        # 统一指针解析当前会话（普通/共享同等对待，isinstance 区分类型）
        storage = current_storage(session.event.user_id)
        shared_session = storage if isinstance(storage, share.SharedSession) else None
    if shared_session is not None and not share.acquire_busy(
            shared_session.code, group_id=session.event.group_id, user_id=session.event.user_id):
        # 对话进行中：先判窗口——只有在该共享会话的发起窗口里才能插话
        if not share.insert_context_allowed(shared_session.code, group_id=session.event.group_id, user_id=session.event.user_id):
            await send_session_msg(session, await window.other_window_reply(
                shared=True, group_id=share.busy_group_id(shared_session.code)))
            return False
        # 窗口内：开启插入模式时成员消息入队（打断并插入），否则提示开启方式
        if not shared_session.insert_enabled:
            await send_session_msg(session, get_message("plugins", __plugin_name__, 'shared_busy', title=f"{shared_session.title}({shared_session.code})") + get_message("plugins", __plugin_name__, 'shared_insert_hint'))
            return False
        image_objects, cq_matches = await safe_get_images(session.bot, text)
        image_urls = [x["file"] for x in image_objects]
        ins_text = text
        for image_cq in cq_matches:
            ins_text = ins_text.replace(image_cq, image_placeholder(image_cq))
        # 文件段处理同 aistop 插入通道：预览回显剔除、用户文件转占位；
        # 只剩回显（无文本无图）时按普通"忙"提示返回，不入队
        ins_text = aistop.strip_file_cq(session.event.user_id, ins_text)
        if ins_text is None and not image_urls:
            await send_session_msg(session, get_message("plugins", __plugin_name__, 'shared_busy', title=f"{shared_session.title}({shared_session.code})"))
            return False
        ins = share.Insert(user_id=session.event.user_id, text=ins_text or "",
                           image_urls=tuple(image_urls), time=get_time_now())
        if not share.enqueue_insert(share.shared_insert_key(shared_session.code), ins):
            await send_session_msg(session, get_message("plugins", __plugin_name__, 'shared_insert_queue_full',
            max_pending=constants.MAX_PENDING_INSERTS))
            return False
        if share.acquire_busy(shared_session.code, group_id=session.event.group_id, user_id=session.event.user_id):
            # 对话恰好在入队后结束：撤回自己的插入，按普通对话继续（锁已由本请求持有）
            share.remove_insert(share.shared_insert_key(shared_session.code), ins)
        else:
            await send_session_msg(session, get_message("plugins", __plugin_name__, 'shared_insert_accepted',
            code=shared_session.code,
            max_pending=constants.MAX_PENDING_INSERTS))
            return False
    try:
        ai_session = storage.ai_session
        routing_allowed = (bool(constants.LLM_TOPIC_ROUTING_ENABLED)
                           and (auto_requested
                                or (args.model is None and allows_auto_model(user))))
        t, tokens_use_dict, messages_dict, tool_call_times = await talk(
            session, text, user, model, ai_session, shared=shared_session,
            resume_data=resume_data, routing_allowed=routing_allowed)
        if not t:
            return False
        pending_messages = messages_dict["messages"]
        prefix = messages_dict["prefix"]
        history_compressed = messages_dict['history_compressed']
        secs = messages_dict['talk_secs']
        is_bot_msg = messages_dict['is_bot_msg']
        if history_compressed > 0:
            prefix = prefix + f"上下文已压缩，使用 {history_compressed} 字\n"
        credits_use = tokens_use_dict["credits_use"]
        cached = tokens_use_dict["cached"]
        total = tokens_use_dict["total"]
        if total <= 0:
            cached_perc = 0
        else:
            cached_perc = cached / total * 100
        message = "\n".join([str(s) for s in pending_messages])
        ai_logger.info(f"msg {t}")
        t = t.replace("[", "&#91;").replace("]", "&#93;")
        message += t
        user_history = storage.load_history()
        summary, _, normals = history.split(user_history)
        context_limit = messages_dict.get("context_limit") or CONTEXT_LIMIT_DEFAULT
        context_tokens = estimate_context_tokens(summary, normals)
        lefts = tokens_use_dict.get("lefts") or {}
        credits_left_now = lefts.get(str(user.id), credits.ai_credits_left(user))
        if not is_bot_msg:
            send_msg = get_message(
                "plugins",
                __plugin_name__,
                'talk_result',
                talk=message,
                tokens_left_now=f"{credits_left_now:,.2f}".rstrip('0').rstrip('.')
                if not superuser_mode
                else "∞",
                talk_time=secs_to_ymdh(secs),
                tool_call_times=tool_call_times,
                cached=f"{cached_perc:,.2f}".rstrip('0').rstrip('.'),
                tokens=f"{total:,.2f}".rstrip('0').rstrip('.'),
                credits=f"{credits_use:,.2f}".rstrip('0').rstrip('.'),
                history_used=f"{context_tokens / context_limit:.2%}",
                prefix=prefix
            )
        else:
            send_msg = get_message(
                "plugins",
                __plugin_name__,
                'talk_result_bot',
                content=message,
                tokens_left_now=f"{credits_left_now:,.2f}".rstrip('0').rstrip('.')
                if not superuser_mode
                else "∞",
                talk_time=secs_to_ymdh(secs),
                tool_call_times=tool_call_times,
                cached=f"{cached_perc:,.2f}".rstrip('0').rstrip('.'),
                tokens=f"{total:,.2f}".rstrip('0').rstrip('.'),
                credits=f"{credits_use:,.2f}".rstrip('0').rstrip('.'),
                history_used=f"{context_tokens / context_limit:.2%}",
                prefix=prefix
            )
        await send_session_msg(
            session,
            send_msg, tips=True
        )
        # user.update()
        return True
    except Exception:
        detail = format_exc()
        ai_logger.error(f"AI 调用错误：{detail}")   # 完整栈只进日志
        # 发给用户的只保留异常类型与首行（完整 traceback 几十行，体验很差）
        lines = [ln.strip() for ln in detail.strip().splitlines() if ln.strip()]
        brief = lines[-1] if lines else "未知错误"
        brief = brief[:300]
        await send_session_msg(session, get_message("config", "unknown_error", ex=brief))
        return False
    finally:
        turn = window.clear(user.id)
        # 共享会话忙锁在所有退出路径（正常/异常/取消）都要释放；残留的插入消息
        # 已无法并入，随释放一并取出并向插入者致歉。普通会话无忙锁，只做插入清点
        if shared_session is not None:
            lost_inserts = share.release_busy(shared_session.code)
            display = (turn.display if turn is not None else None) \
                or f"{shared_session.title}({shared_session.code})"
        elif turn is not None and turn.insert_key:
            lost_inserts = share.consume_inserts(turn.insert_key)
            display = turn.display
        else:
            lost_inserts = []
            display = None
        for lost in lost_inserts:
            await send_to_user(
                session.bot,
                lost.user_id,get_message("plugins",
                        __plugin_name__,
                        'shared_insert_lost', code=display or ""
                    )
                )


async def talk(session, text, user: u.User, model: str, ai_session=history.DEFAULT_SESSION, shared=None, resume_data=None, routing_allowed: bool = False):
    window.mark_running(user.id)
    with open("./static/glossary.md") as gl:
        glossary = gl.read()
    with open("./static/telia.txt") as tel:
        telia = tel.read()
    docs = read_doc_md() or ""
    tips = get_character_item("bot_info", "tips", default="无提示")
    if isinstance(tips, list):
        tips = [character_format(t) for t in tips]
    else:
        tips = [tips]
    tips_str = [f"- {t}\n" for t in tips]
    skills = {
        "worldview_settings": "漠月、漠星和九九/九镹所在世界观相关的设定合集，在有世界观相关的问题可以调用。",
        # "visual_design_artifact": "Generate art & visual-design artifacts as self-contained deliverables — SVG illustrations, icons, logos, cartoon scenes, SMIL loop animations, HTML/CSS visual pages, generative patterns — each verified by rendering. Use whenever the user asks to 画/设计/生成 anything visual, e.g. \"画一个……的 SVG 小动画\", \"设计一个 logo/图标/头像/海报/封面/banner\", \"来个循环动画/生成艺术/粒子效果\", or asks to fix or beautify an existing visual artifact (形状断开、云朵颠倒、配色乱、构图歪、比例怪 etc.). Even a bare \"帮我画个…\" counts. Document deliverables (docx/pptx/pdf) have their own skills, but the visual principles here still apply to their embedded graphics."
    }
    skills_text = "\n".join([f"{i + 1}. {k}: {v}" for i, (k, v) in enumerate(skills.items())])
    ai_helper = AIHelper(user.id, session=session, model=model, ai_session=ai_session, shared_session=shared, resume_data=resume_data, routing_allowed=routing_allowed)
    context_budget = int((ai_helper.model_entry.get("context_limit") or CONTEXT_LIMIT_DEFAULT) * COMPRESS_TRIGGER_RATIO)
    role = read_from_path("./ai_configs.json")[__plugin_name__]["system"].format(docs=docs, glossary=glossary, tips=tips_str, time=get_time_now(), telia=telia, skills=skills_text, max_tool_call_times=MAX_TOOL_CALL_TIMES, context_budget=f"{context_budget:,}")
    # 新会话默认开启插入模式：只在会话尚未存在（= 此刻创建）时登记，
    # 用户事后 -c ins 关闭的不会被这里加回
    if shared is None:
        new_st = AISession(user.id, ai_session)
        if not new_st.exists():
            enable_normal_insert(user.id, ai_session)
    # 进行中的对话登记：无论是否开启插入模式都要记下发起窗口与共享标识
    # （窗口判定依赖它；插入队列键与展示名仅在开启插入模式时有效）
    display = ai_helper.shared.code if ai_helper.shared is not None else ai_helper.ai_session
    # 实时查询（不用构造期快照：新会话的插入模式在构造之后才登记、会话名也可能被 AI 改）
    insert_on = ai_helper.insert_enabled_now()
    window.register(
        user.id,
        group_id=session.event.group_id,
        shared=ai_helper.shared is not None,
        display=display,
        insert_key=ai_helper.insert_key if insert_on else "",
        insert_enabled=insert_on,
    )
    # 开始前先清空放置上轮会话强制结束之类的问题
    ai_helper.delete_temp()
    # aistop 登记：预处理器 / /ai stop 可随时取消本任务（长工具执行中也即时生效）
    aistop.register_turn(session.event.group_id, user.id, asyncio.current_task(),
                         agent=ai_helper)
    try:
        result = await ai_helper.user_talk(session, role, user, text)
    except asyncio.CancelledError:
        # 取消分两类：
        # - /ai stop 主动取消：清快照 + 结算 + 中断文案（用户明确不要继续了）；
        # - 外部取消（Ctrl+C 重启等进程退出）：保留快照供重启后 /ai --continue 恢复，
        user_stopped = aistop.stop_requested(session.event.group_id, user.id)
        if user_stopped:
            clear_snapshot(user.id)
        ai_helper.delete_temp()
        if not user_stopped:
            ai_logger.warning(
                f"用户 {user.id} 的会话被外部中断（进程退出），快照已保留，可 /ai --continue 恢复")
            try:
                await send_session_msg(session, get_message(
                    "plugins", __plugin_name__, "ai_send_interrupted",
                    credits="未知", left="未知"))
            except Exception:
                pass
            return False, {}, {}, 0
        try:
            tokens_use_dict = ai_helper.settle_once()   # 幂等：重复调用不会二次扣费
            lefts = tokens_use_dict.get("lefts", {})
            share_used = tokens_use_dict["credits_split"].get(str(user.id))
            left = lefts.get(str(user.id))
            fmt = lambda x: f"{x:,.2f}".rstrip('0').rstrip('.') if x is not None else "未知"
            await send_session_msg(
                session,
                get_message("plugins", __plugin_name__, "ai_send_interrupted",
                            credits=fmt(share_used), left=fmt(left))
            )
        except Exception:
            ai_logger.error(f"aistop 中断结算失败：{format_exc()}")
            try:
                await send_session_msg(session, get_message("plugins", __plugin_name__, "ai_send_interrupted", credits="未知", left="未知"))
            except Exception:
                pass   # 进程退出阶段协议端已不可用：通知放弃，不再让异常逃出收尾分支
        return False, {}, {}, 0
    except BaseException:
        # 异常中断：temp（含本轮下载的视频）也要清理，快照保留供 --continue 恢复
        ai_helper.delete_temp()
        raise
    finally:
        aistop.unregister_turn(session.event.group_id, user.id)
    # 对话正常结束（含主动中断）→ 快照已完成使命；异常死亡时快照残留供 --continue 恢复
    clear_snapshot(user.id)
    ai_helper.delete_temp()
    return result
