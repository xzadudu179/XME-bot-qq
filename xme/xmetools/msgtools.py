from nonebot import MessageSegment, Message, NoneBot
from aiocqhttp import Event, ApiError, ActionFailed
import config
# import config
from xme.xmetools.texttools import get_at_id, get_msg_len, text_moderations
from xme.xmetools.randtools import random_percent, str_choice
from xme.xmetools.debugtools import debugging
from xme.xmetools.bottools import get_group_name, get_stranger_name, get_user_name
from xme.xmetools.cmdtools import send_cmd, get_cmd_by_alias
from xme.xmetools.debugtools import debug_msg
from nonebot.log import logger
from xme.xmetools.dicttools import set_value
from xme.xmetools.specialtips import SpecialTip, SpecialTipContext, eligible_special_tips, mark_special_tip_used, pick_special_tip, resolve_tip_params, roll_special_tip
from xme.xmetools.logtools import ColoredFormatter
from nonebot.session import BaseSession
from nonebot.command import CommandSession
from PIL import Image
from dataclasses import dataclass
import asyncio
import re
import time
import base64
import traceback
from io import BytesIO
from bot_variables import command_msgs
from xme.xmetools.imgtools import gif_to_base64, get_url_image, limit_size, image_to_base64
from xme.xmetools.animtools import is_animated
from character import character_format, get_character_item, get_message
from logging.handlers import TimedRotatingFileHandler
import logging
import os
import random

async def analyze_risk(results, bot, event: Event, risk_send_to_superusers = False, session=None, strictness = 3):
    """分析风控返回的记录，返回 {"result": 是否放行, "reason": 原因}。

    本函数必定返回 dict：没有任何可判定记录时（风控返回空 result_list，或风险等级
    是未知值）按「未被标记」放行并记 warning。调用方直接取 ["result"] 即可。
    """
    for result in (results or []):
        risk = result['risk_level']
        level = {
            "PASS": "无危害",
            "REVIEW": "需要审查",
            "BLOCK": "是违规内容",
            "REJECT": "是明显违规内容",
            "HIGH": "是高危内容",
        }
        risk_type = "无"
        if risk != "PASS":
            risk_type = result.get("risk_type", ['未知'])
            if len(risk_type) < 1:
                risk_type = "未知"
            else:
                risk_type = risk_type[0]
        logger.info(f"分析完成，risk: {risk} {level.get(risk, '风险性未知')} risktype:{risk_type}")
        warning_text = f"{await get_stranger_name(event.user_id)} 在群 {await get_group_name(event.group_id)}要发送的消息识别的内容可能有风险。risktype:{risk_type}"
        if session is not None:
            warning_text = f"{await get_stranger_name(session.event.user_id)} 在群 {await get_group_name(session.event.group_id)}发送的参数为 \"{session.current_arg_text.strip()}\"\n 相关消息识别的内容{level.get(risk, '风险性未知')}。risktype:{risk_type}"
        risk_text = f"{await get_stranger_name(event.user_id)} 在群 {await get_group_name(event.group_id)}调用的指令{level.get(risk, '风险性未知')}。risktype:{risk_type}"
        match risk:
            case "PASS":
                return {"result": strictness > 1, "reason": f""}
            case "REVIEW":
                logger.warning(warning_text)
                if risk_send_to_superusers:
                    await send_to_superusers(bot, warning_text)
                return {"result": strictness > 2, "reason": f""}
            case "BLOCK":
                # logger.warning(risk_text)
                logger.warning(warning_text)
                if risk_send_to_superusers:
                    await send_to_superusers(bot, warning_text)
                return {"result": strictness > 3, "reason": "可能有违规内容"}
            case "REJECT":
                logger.warning(risk_text)
                if risk_send_to_superusers:
                    await send_to_superusers(bot, risk_text)
                return {"result": strictness > 4, "reason": "有违规内容"}
            case "HIGH":
                logger.warning(risk_text)
                if risk_send_to_superusers:
                    await send_to_superusers(bot, risk_text)
                return {"result": strictness > 5, "reason": "有高危内容"}
    # 风控没有给出任何可判定的记录：按未被标记放行。
    # 这里必须有兜底 return——缺了它会让 None 流到调用方（如 /ai 回复风控处的
    # moderation_result["result"]），在风控返回空 result_list 时直接 TypeError
    logger.warning(f"风控没有返回可判定的记录，按放行处理：{str(results)[:200]}")
    return {"result": True, "reason": ""}

# 风控重试的超时（秒）：正常请求用 text_moderations 默认超时，重试快速失败
_MODERATION_RETRY_TIMEOUT = 15


async def _moderate_text(text: str, label: str) -> dict:
    """请求文本风控：失败短超时重试一次，仍失败按「无风险」放行（fail-open）。

    风控服务不可用 ≠ 内容违规——fail-closed 会把风控抖动变成误杀正常内容
    （曾把跑了一分多钟的 /ai 正常回答整轮拦截替换）。重试用短超时，快速失败；
    两次失败都只记 warning（最终失败附堆栈一次，便于排查非超时类异常），
    返回空 result_list 让 analyze_risk 走「未被标记」放行分支。
    """
    try:
        return await text_moderations(text)
    except Exception as ex:
        logger.warning(f"[{label}] 文本风控请求失败（{type(ex).__name__}: {str(ex)[:120]}），短超时重试一次")
    try:
        return await text_moderations(text, timeout=_MODERATION_RETRY_TIMEOUT)
    except Exception as ex:
        logger.warning(f"[{label}] 文本风控重试仍失败（{type(ex).__name__}: {str(ex)[:120]}），按无风险放行",
                       exc_info=True)
        return {"result_list": []}


async def event_is_text_can_send(bot, event: Event, text: str, strictness=3, risk_send_to_superusers = False):
    logger.info(f"正在分析 \"{text}\"")
    response = await _moderate_text(text, label="event")
    try:
        return await analyze_risk(response.get("result_list", []), bot, event,
                                  risk_send_to_superusers=risk_send_to_superusers, strictness=strictness)
    except Exception as ex:
        # 判定阶段异常是本地逻辑错误（bug）：与请求失败不同，按拦截处理更安全
        logger.exception("文本风控判定阶段出错")
        return {"result": False, "reason": f"文本风控出现未知错误：{ex}"}


async def is_text_can_send(session: CommandSession, text: str, strictness=3):
    logger.info(f"正在分析 \"{text}\"")
    response = await _moderate_text(text, label="session")
    try:
        return await analyze_risk(response.get("result_list", []), session.bot, session.event,
                                  True, session, strictness)
    except Exception as ex:
        logger.exception("文本风控判定阶段出错")
        return {"result": False, "reason": f"文本风控出现未知错误：{ex}"}


def get_tips(message: str = "", session: BaseSession | None = None) -> str:
    """随机获取一条 tip 文本（包含特殊tips）

    有会话时：必现类（perc=100）命中优先返回并记账，否则按"已出名额"决策——
    掷点类（0<pers<100）各自掷 perc 抢占，都未掷中从混合池抽取；
    无会话时只返回普通随机 tip（特殊 tip 需要绑定用户记账）。
    """
    if session is None:
        return get_message("bot_info", "tips")
    context = SpecialTipContext(message=message, session=session)
    return _guaranteed_tip_text(context) or _granted_tip_text(context)

# tip 段头部：分隔线 + "tip：" 前缀，正文接 tip 文本
TIP_HEADER = "\n-------------------\ntip："

# 长消息折叠：群聊超 1200、私聊超 3000（get_msg_len 口径）自动转聊天记录；
# 聊天记录内容按 5000 字一块拆分，块边界不切 CQ 码
GROUP_MSG_FOLD_LEN = 1200
PRIVATE_MSG_FOLD_LEN = 3000
FORWARD_NODE_MAX_CHARS = 5000

def _guaranteed_tip_text(context: SpecialTipContext) -> str:
    """取必现类（perc=100）特殊 tip 文本并记账：命中返回渲染文本，否则空串"""
    tip = pick_special_tip(context)
    if tip is None:
        return ""
    return _render_special_tip(tip, context)

def _granted_tip_text(context: SpecialTipContext) -> str:
    """出 tip 名额已定时决定内容：掷点类（0<pers<100）各自掷 perc 抢占出场，都未掷中回落混合池"""
    tip = roll_special_tip(context)
    if tip is not None:
        text = _render_special_tip(tip, context)
        if text:
            return text
    return _draw_tip_text(context)

def _render_special_tip(tip: SpecialTip, context: SpecialTipContext) -> str:
    """渲染一条特殊 tip 文本：解析 params（支持 ctx 求值项）后随机取文本变体并格式化

    params 解析失败或角色文件缺文本返回空串（此时不记账，由调用方回落）。
    """
    params = resolve_tip_params(tip, context)
    if params is None:
        return ""
    raw = get_character_item("bot_info", "special_tips", tip.id, default="")
    text = str_choice(raw)
    if not text:
        logger.warning(f"特殊 tip {tip.id} 条件命中但角色文件缺少文本，回落普通 tip")
        return ""
    mark_special_tip_used(tip, context.user_id)
    return character_format(str(text), **params)

def _draw_tip_text(context: SpecialTipContext) -> str:
    """从普通 tips 与池掺杂类（perc=0）特殊 tip 的混合池中随机抽一条 tip 文本（特殊 tip 抽中即记账）

    池中每条普通 tip 和特殊 tip 文本变体权重相同；池为空返回空串。
    """
    pool: list[tuple[SpecialTip | None, str, dict]] = []
    normal = get_character_item("bot_info", "tips")
    for text in (normal if isinstance(normal, list) else [normal]):
        if text:
            pool.append((None, str(text), {}))
    for tip in eligible_special_tips(context):
        params = resolve_tip_params(tip, context)
        if params is None:
            continue
        raw = get_character_item("bot_info", "special_tips", tip.id, default=None)
        for text in (raw if isinstance(raw, list) else [raw]):
            if text:
                pool.append((tip, str(text), params))
    if not pool:
        return ""
    chosen_tip, text, params = random.choice(pool)
    if chosen_tip is not None:
        mark_special_tip_used(chosen_tip, context.user_id)
    return character_format(text, **params)

def build_tip_suffix(message: str, session: BaseSession, tips_percent: float | int) -> str:
    """计算消息应附加的 tip 后缀

    perc=100 的特殊 tip 条件命中且该用户今天未出现过时直接附加并记账（必现）；
    否则按 tips_percent 掷出 tip 名额：掷中后 0<pers<100 的特殊 tip 各自掷 perc
    抢占出场（掷中即附加并记账），都未掷中从普通 tips 与 perc=0 特殊 tip 的混合池
    抽取。都不出现返回空串。
    """
    context = SpecialTipContext(message=message, session=session)
    text = _guaranteed_tip_text(context)
    if text:
        return TIP_HEADER + text
    if random_percent(tips_percent):
        text = _granted_tip_text(context)
        if text:
            return TIP_HEADER + text
    return ""

def setup_logger(name: str, filename: str):
    log_dir = f"./logs/{name}"
    os.makedirs(log_dir, exist_ok=True)
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    log_file = os.path.join(log_dir, f"{filename}.log")
    handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8"
    )
    handler.suffix = "%Y-%m-%d"
    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(message)s"
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    # 控制台输出（文件日志保持纯文本）
    console = logging.StreamHandler()
    console.setFormatter(ColoredFormatter(
        "[%(asctime)s] [%(levelname)s] %(message)s"
    ))
    logger.addHandler(console)
    # 自带 handler 的 logger 不再向 root 传播：否则 root 上的库日志接管 handler
    # 会把同一条消息再打一遍，还会重复写进 events.log
    logger.propagate = False
    return logger

def setup_send_logger():
    return setup_logger("send", "bot_send_logs")
    # log_dir = "./logs/send"
    # os.makedirs(log_dir, exist_ok=True)

    # logger = logging.getLogger("send")
    # logger.setLevel(logging.INFO)

    # log_file = os.path.join(log_dir, "bot_send_logs.log")

    # handler = TimedRotatingFileHandler(
    #     log_file,
    #     when="midnight",
    #     interval=1,
    #     backupCount=30,
    #     encoding="utf-8"
    # )

    # handler.suffix = "%Y-%m-%d"

    # formatter = logging.Formatter(
    #     "[%(asctime)s] [%(levelname)s] %(message)s"
    # )
    # handler.setFormatter(formatter)

    # logger.addHandler(handler)

    # # 控制台输出
    # console = logging.StreamHandler()
    # console.setFormatter(formatter)
    # logger.addHandler(console)

    # return logger

SEND_LOGGER = setup_send_logger()

async def aget_arg_with_timeout(session, timeout_secs, prompt=None) -> str | None:
    try:
        reply: str = await asyncio.wait_for(aget_session_msg(session, prompt), timeout=timeout_secs)
        return reply
    except asyncio.TimeoutError:
        return None

async def aget_arg_with_retry(session, prompt=None, *, is_valid=None, attempts: int = 3,
                              timeout_secs: float = 60.0, retry_prompt=None) -> str | None:
    """多次询问用户输入：拿到通过校验的回复即返回，否则返回 None。

    - `timeout_secs` 是**总**等待上限：每次询问只等剩余时间，用完即止（不会超总预算）；
    - `is_valid` 是校验函数（依赖注入）：不传则任何非空回复都算通过；
    - `retry_prompt` 为重问时的提示文案，不传则沿用 `prompt`。

    与 `aget_arg`（单次、规则不通过由 nonebot 抛错）不同：本函数自己管次数与总超时、
    自行重问，适合"用户回复内容需要校验、拿不到就继续往下走"的场景（如让用户选模型）。
    注意：等待期间用户消息经 nonebot 的 arg 通道送达，调用方需保证该窗口内消息没被
    其他预处理器吞掉（ai_helper 的做法见 aistop.set_awaiting_reply）。
    """
    check = is_valid or (lambda reply: bool((reply or "").strip()))
    deadline = time.monotonic() + max(0.0, float(timeout_secs))
    ask = prompt
    for _ in range(max(1, int(attempts))):
        remain = deadline - time.monotonic()
        if remain <= 0:
            break
        reply = await aget_arg_with_timeout(session, timeout_secs=remain, prompt=ask)
        if reply is None:
            break   # 超时：不再重复询问
        if check(reply):
            return reply
        if retry_prompt is not None:
            ask = retry_prompt
    return None


class _CMD_END:
    def __repr__(self):
        return "CMD_END"
CMD_END = _CMD_END()

async def aget_arg(
        session: CommandSession,
        prompt: Message | str,
        rules,
        error: Message | str = "",
        error_too_many: Message | str = "",
        can_use_cmd = False,
        max_times=3,
        **kwargs
    ):
    """异步获取用户输入的内容作为参数

    Args:
        session (CommandSession): 用户 session
        prompt (Message | str): bot 发送的提示语句
        error (Message | str): 出现错误时，bot在发送提示语句前额外增加的内容
        error_too_many (Message | str): 错误次数太多时返回的消息
        rules (_type_): 判定回复是否合法的函数，返回 bool
        max_times (int, optional): 最大尝试次数. Defaults to 3.

    Returns:
        (Any | None): 用户的回复，指令结束或空
    """
    for times in range(1, max_times + 1):
        msg = prompt if times == 1 else f"{error}{prompt}"
        reply = await aget_session_msg(session, msg, can_use_command=can_use_cmd, **kwargs)
        try:
            if not reply:
                await send_session_msg(session, get_message("config", "aget_no_content"))
                continue
            if reply is CMD_END:
                return CMD_END
            if rules(reply):
                return reply
        except Exception:
            raise
    if error_too_many:
        await send_session_msg(session, error_too_many)
    return None

def add_to_open_cmd_msgs(event_msg_id, cmd_msg_id) -> bool:
    if cmd_msg_id is None:
        return False
    # 统一存 {"message_id": id}：bot.send 系返回的是 dict，send_forward_msg 取的是
    # 裸 int，混存会让撤回清理端（group_recall 按 dict 读）抛 TypeError
    if not isinstance(cmd_msg_id, dict):
        cmd_msg_id = {"message_id": cmd_msg_id}
    msgs = command_msgs.get(event_msg_id, None)
    if msgs is None:
        return False
    set_value("ids", search_dict=msgs, set_method=lambda v: v + [cmd_msg_id])
    return False

def _gif_msg_sync(input_path, scale=1):
    """gif_msg 的同步解码/缩放部分（逐帧 PIL 操作，帧多时秒级，须在后台线程跑）。"""
    img = Image.open(input_path)
    frames = []
    for frame in range(img.n_frames):
        img.seek(frame)  # 选中当前帧
        resized_frame = img.resize(
            (img.width * scale, img.height * scale), Image.Resampling.NEAREST
        )  # 放大
        frames.append(resized_frame.convert("RGBA"))
    return gif_to_base64(img, frames)


async def gif_msg(input_path, scale=1):
    b64 = await asyncio.to_thread(_gif_msg_sync, input_path, scale)
    debug_msg("gif b64 success")
    try:
        result = await asyncio.to_thread(create_image_message, b64)
        return result
    except Exception as e:
        logger.error(f"发生错误: {e}")
        logger.exception(traceback.format_exc())
        return MessageSegment.text("[图片加载失败]")


def _open_image_sync(path_or_image):
    """按路径打开本地图片；传已是 Image 对象则原样返回，路径打不开（如 url）返回 None。"""
    if not isinstance(path_or_image, str):
        return path_or_image
    try:
        return Image.open(path_or_image)
    except Exception:
        return None


def _encode_image_sync(image, max_size, to_jpeg):
    """image_msg 的同步编码部分（缩放 + 循环压缩编码，须在后台线程跑）。"""
    if max_size > 0:
        image = limit_size(image, max_size)
    return image_to_base64(image, to_jpeg)


async def image_msg(path_or_image, max_size=0, to_jpeg=True, summary=get_message("config", "image_summary")):
    """获得可以直接发送的图片消息

    Args:
        path_or_image (str | Image | bytes): 图片路径、图片或已编码图片 bytes
            （bytes 为动图时直接 base64 透传，避免重编码丢动画）
        max_size (int): 图片最大大小，超过会被重新缩放. Defaults to 0.
        to_jpeg (bool): 是否转换为 Jpeg 格式
        summary (str): 图片消息预览

    Returns:
        MessageSegment: 消息段
    """
    if isinstance(path_or_image, (bytes, bytearray)):
        image = Image.open(BytesIO(path_or_image))
        if is_animated(image):
            b64 = base64.b64encode(path_or_image).decode()
        else:
            b64 = await asyncio.to_thread(_encode_image_sync, image, max_size, to_jpeg)
    else:
        image = await asyncio.to_thread(_open_image_sync, path_or_image)
        if image is None:
            # 本地路径打不开：按 url 下载（异步下载路径不变）
            image = await get_url_image(path_or_image)
        b64 = await asyncio.to_thread(_encode_image_sync, image, max_size, to_jpeg)
    debug_msg("b64 success")
    try:
        # 将消息发送的同步方法放到后台线程执行
        result = await asyncio.to_thread(create_image_message, b64, summary=summary)
        return result
    except Exception as e:
        logger.error(f"发生错误: {e}")
        logger.exception(traceback.format_exc())
        return MessageSegment.text("[图片加载失败]")

def create_image_message(b64: str, summary: str="[漠月的图片~]"):
    """同步发送图片消息"""
    try:
        # return MessageSegment.image(f'base64://{b64}', cache=True, timeout=10)
        return MessageSegment(type_="image", data={
            'file': f"base64://{b64}",
            'cache': 1,
            'timeout': 10,
            'summary': summary,
        })
    except Exception as e:
        logger.error(f"发送图片时出错: {e}")
        logger.exception(traceback.format_exc())
        raise e

def change_group_message_content(message_dict, new_content, user_id=None, nickname=None) -> MessageSegment:
    """修改群消息内容

    Args:
        message_dict (_type_): 消息字典
        new_content (_type_): 新内容
        user_id (int, optional): 消息用户 id. Defaults to None.
        nickname (int, optional): 消息用户名. Defaults to None.

    Returns:
        MessageSegment: 消息节点
    """
    if not user_id:
        user_id = message_dict["sender"]["user_id"]
    if not nickname:
        card = message_dict["sender"].get("card", "")
        nickname = message_dict["sender"]["card"] if card else message_dict["sender"]["nickname"]
    message = MessageSegment.node_custom(user_id=user_id, nickname=nickname, content=new_content)
    return message

async def send_to_superusers(bot: NoneBot, message):
    for u in config.SUPERUSERS:
        SEND_LOGGER.info(f'Sending message to {u}: {message}')
        await bot.send_private_msg(user_id=u, message=message)

async def send_forward_msg(bot: NoneBot, event: Event, messages: list[MessageSegment]):
    """发送合并转发消息（群聊/私聊均可）。

    群聊走 send_forward_msg(group_id=...)；私聊先尝试 send_forward_msg(user_id=...)，
    失败再退回 send_private_forward_msg（不同 OneBot 实现端支持的接口名不同）。
    Args:
        bot (NoneBot): bot
        event (Event): 消息事件
        messages (list[MessageSegment]): 消息列表
    """
    from xme.xmetools.bottools import bot_call_action
    nodes = Message(messages)
    if event.group_id is not None:
        result = await bot_call_action(bot, "send_forward_msg", messages=nodes,
                                       group_id=event.group_id, user_id=event.user_id)
    else:
        try:
            result = await bot_call_action(bot, "send_forward_msg", messages=nodes,
                                           user_id=event.user_id)
        except ApiError:
            result = await bot_call_action(bot, "send_private_forward_msg",
                                           messages=nodes, user_id=event.user_id)
    msg_id = (result or {}).get("message_id")
    debug_msg(f"{msg_id=}")
    if msg_id:
        add_to_open_cmd_msgs(event.message_id, msg_id)

_CQ_CODE_PATTERN = re.compile(r"\[CQ:[^\]]*\]")

def split_msg_chunks(msg: str, max_chars: int = FORWARD_NODE_MAX_CHARS) -> list[str]:
    """把消息文本按 max_chars 一块拆分，块边界不切 CQ 码，且 CQ 码与其紧邻的
    前文保持在同一块——图片始终嵌在文字里而不是单独成一条节点，与折叠前的
    观感一致。

    分组：每个 CQ 码连同它前面的那段文本构成「锚段」（原子，不内切）；CQ 码
    之后的纯文本是「自由文本」，可被逐字硬切。锚段自身超长（超长文本 + 码）时
    其文本部分退回硬切，码仍保持完整；自身超过 max_chars 的单个码（如 base64
    大图）自成一块。空文本返回空列表。
    """
    tokens: list[tuple[str, bool]] = []   # (内容, 是否 CQ 码)
    pos = 0
    for match in _CQ_CODE_PATTERN.finditer(msg):
        if match.start() > pos:
            tokens.append((msg[pos:match.start()], False))
        tokens.append((match.group(), True))
        pos = match.end()
    if pos < len(msg):
        tokens.append((msg[pos:], False))

    # 锚段：文本 + 其后紧邻的 CQ 码（原子）；码之后的纯文本为自由文本
    groups: list[tuple[str, bool]] = []   # (内容, 是否原子)
    pending: list[str] = []
    for token, is_cq in tokens:
        if not token:
            continue
        pending.append(token)
        if is_cq:
            groups.append(("".join(pending), True))
            pending = []
    if pending:
        groups.append(("".join(pending), False))

    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0

    def flush() -> None:
        nonlocal buf, buf_len
        if buf:
            chunks.append("".join(buf))
            buf = []
            buf_len = 0

    def append_text(text: str) -> None:
        """自由文本：按剩余空间逐字硬切。"""
        nonlocal buf_len
        while text:
            space = max_chars - buf_len
            if space <= 0:
                flush()
                continue
            take = text[:space]
            buf.append(take)
            buf_len += len(take)
            text = text[len(take):]

    def append_atomic(seg: str) -> None:
        """原子段：整段进当前块或下一块；超长时拆出尾部 CQ 码，文本硬切、码保持完整。"""
        nonlocal buf_len
        if len(seg) <= max_chars:
            if buf_len and buf_len + len(seg) > max_chars:
                flush()
            buf.append(seg)
            buf_len += len(seg)
            return
        idx = seg.rindex("[CQ:")
        if idx <= 0:
            # 自身超长的单个 CQ 码：自成一块，不拆
            flush()
            buf.append(seg)
            buf_len += len(seg)
            return
        append_text(seg[:idx])
        append_atomic(seg[idx:])

    for seg, atomic in groups:
        if atomic:
            append_atomic(seg)
        else:
            append_text(seg)
    flush()
    return chunks

def get_user_id_from_arg(arg: str) -> int | None:
    """从消息参数里解析目标 qq：支持 [CQ:at,qq=...] 与纯数字两种写法。

    - at 段允许不在参数开头（如 "让 [CQ:at,qq=...] 看一下"）；参数里有多个 at 时取第一个；
    - 纯数字形式顺带接受全角数字（中文输入法常见，int() 本身支持）；
    - 解析不出（空、纯文字、残缺的 at 段）返回 None，调用方自行决定怎么提示。
    CQ 码里取 id 复用 texttools.get_at_id（该解析的唯一入口），不另写一套拆分逻辑。
    """
    text = (arg or "").strip()
    if not text:
        return None
    at_start = text.find("[CQ:at,qq=")
    if at_start >= 0:
        segment = text[at_start:]
        end = segment.find("]")            # 截到该 at 段结束，避免 get_at_id 取到靠后的 at
        if end >= 0:
            segment = segment[:end + 1]
        try:
            return get_at_id(segment)
        except (ValueError, IndexError):
            return None
    return int(text) if text.isdigit() else None


def get_pure_text_message(message: dict) -> str:
    """获取纯文本消息

    Args:
        message (dict): 消息字典

    Returns:
        str: 纯文本消息
    """
    message_segs = message['message']
    msgs = []
    for msg in message_segs:
        if msg['type'] != "text":
            msgs.append(f"&#91;{msg['type']}&#93;")
        msgs.append(msg['data'].get('text', ""))
    return "".join(msgs)


# raw_message 里的回复段（[CQ:reply,id=123] 或带其它参数；id 可能是负数，如 -572406172）
_REPLY_CQ_RE = re.compile(r"\[CQ:reply,[^\]]*?id=(-?\d+)")
# 消息 id：允许负号（QQ NT 会给出负的消息 id）
_MESSAGE_ID_RE = re.compile(r"-?\d+")


def _parse_message_id(raw_id) -> int | None:
    """把回复段里的 id 解析成 int；不是数字（含负号）返回 None。"""
    text = str(raw_id if raw_id is not None else "").strip()
    if not _MESSAGE_ID_RE.fullmatch(text):
        return None
    return int(text)


@dataclass(frozen=True)
class RepliedMessage:
    """一条被回复的消息：内容与发送者。"""
    message_id: int
    user_id: int          # 发送者 qq（取不到为 0）
    text: str             # 纯文本内容（图片等非文本段显示为 [类型] 占位）
    raw_message: str


def get_reply_message_id(event) -> int | None:
    """取这条消息回复的那条消息 id：优先看 reply 消息段，其次从 message/raw_message 的 CQ 码里找。

    兼容各种协议端形态：message 可能是 Message、消息段列表、消息段字典或 CQ 字符串；
    消息 id 可能是负数（QQ NT），所以按带符号整数解析。不是回复（或没有 id）返回 None。
    """
    segments = event.get("message")
    if isinstance(segments, str):
        # message 本身是 CQ 字符串：直接从里面找
        matched = _REPLY_CQ_RE.search(segments)
        if matched is not None:
            return int(matched.group(1))
    elif segments:
        for seg in segments:
            seg_type = getattr(seg, "type", None) or (seg.get("type") if isinstance(seg, dict) else None)
            if seg_type != "reply":
                continue
            data = getattr(seg, "data", None) or (seg.get("data") if isinstance(seg, dict) else None) or {}
            message_id = _parse_message_id(data.get("id"))
            if message_id is None:
                message_id = _parse_message_id(data.get("message_id"))
            if message_id is not None:
                return message_id
    matched = _REPLY_CQ_RE.search(event.get("raw_message") or "")
    if matched is not None:
        return int(matched.group(1))
    logger.warning(f"消息里没找到回复 id：message={segments!r} "
                   f"raw_message={event.get('raw_message')!r}")
    return None


async def get_replied_message(bot: NoneBot, event) -> RepliedMessage | None:
    """取这条消息回复的消息内容与发送者；不是回复、消息取不到都返回 None。

    内容走 get_msg 接口，非文本段（图片、表情等）在 text 里显示为 [类型] 占位。
    """
    message_id = get_reply_message_id(event)
    if message_id is None:
        return None
    try:
        data = await bot.api.get_msg(message_id=message_id)
    except Exception as ex:
        logger.warning(f"获取被回复的消息失败（id={message_id}）：{ex}")
        return None
    if not isinstance(data, dict):
        return None
    segments = data.get("message")
    text = get_pure_text_message({"message": segments}) if isinstance(segments, list) else ""
    if not text:
        text = str(data.get("raw_message") or "")
    return RepliedMessage(
        message_id=int(data.get("message_id") or message_id),
        user_id=int(data.get("user_id") or 0),
        text=text.strip(),
        raw_message=str(data.get("raw_message") or ""),
    )

async def send_event_msg(bot: NoneBot, event: Event, message, at=True, reply=False, debug=False, **kwargs):
    event.message_id
    if debug and not debugging():
        return
    SEND_LOGGER.info(f'Sending message: {message}')
    debug_prefix = "" if not debug else "[DEBUG] "
    msg_id = await bot.send(event, debug_prefix + message, at_sender=at, **kwargs)
    add_to_open_cmd_msgs(event.message_id, msg_id)
    # from xme.plugins.commands.xme_user.classes.user import User
    # u: User = User.load(event.user_id)
    # if u is None:
    #     return
    # u.record_call()

async def msg_preprocesser(session: BaseSession, message: Message, send_time=-1):
    funcs = {
    }
    msg = message.extract_plain_text()
    msg = msg.replace("\n", "\\n").replace("\r", "\\r")
    if msg and msg is not None and message is not None:
        # logger.info(f"XME-DEON-BOT 即将发送如下消息：\"{msg}\"")
        SEND_LOGGER.info(f'Message at {session.event.group_id} from user {session.event.user_id} called reply: {msg}')
    if send_time >= 0:
        message += "\n" + get_message("config", "message_time", secs=send_time)
    for func in funcs:
        result = await func(message, session)
        if result and isinstance(result, str):
            message = result
    return message


async def aget_session_msg(session: CommandSession, prompt=None, at=True, linebreak=True, tips=False, tips_percent: float | int = 50, debug=False, can_use_command=False, command_func=None, func_kwargs: dict= {}, check_prohibited_words=False, **kwargs):
    """异步获取会话回复消息，并设置 prompt

    Args:
        session (CommandSession): 指令会话
        prompt (MessageSegment | str): Prompt 消息
        at (bool, optional): 是否 at 用户. Defaults to True.
        linebreak (bool, optional): 是否在结尾换行. Defaults to True.
        tips (bool, optional): 是否使用 Tips. Defaults to False.
        tips_percent (float | int, optional): Tips 出现的概率. Defaults to 50.
        debug (bool, optional): 是否仅在 Debug 环境启用. Defaults to False.
        can_use_command (bool, optional): 用户的回复是否可以使用指令. Defaults to False.
        command_func (function, optional): 若用户回复为指令且可以使用指令，指令所使用的函数。默认会传入 reply 参数. Defaults to None.
        func_kwargs (dict, optional): 指令使用函数的参数. Defaults to {}.

    Returns:
        Any: 用户回复
    """
    debug_prefix = "" if not debug else "[DEBUG] "
    if debug and not debugging():
        return
    msg = str(prompt) if prompt is not None else ""
    if msg and msg[-1] in ["\n", "\r"]:
        msg = msg[:-1]
    is_nline_start = True if msg and msg[0] == "\n" else False
    msg = await msg_preprocesser(session, Message(msg))
    tip_suffix = build_tip_suffix(msg, session, tips_percent) if tips else ""
    reply = await session.aget(
        prompt="" if prompt is None else (
            debug_prefix + (
                "\n" if
                    is_nline_start and
                    at and
                    linebreak and
                    session.event.group_id is not None
                else ""
            ) +
            msg +
            tip_suffix
        ), at_sender=at, **kwargs)
    if can_use_command and get_cmd_by_alias(reply):
        if command_func:
            return await command_func(reply, **func_kwargs)
        await send_cmd(reply, session)
        return CMD_END
    return reply

async def send_session_msg(session: BaseSession, message: Message, at=True, linebreak=True, tips=False, tips_percent: float | int = 50, debug=False, check_prohibited_words=False, merge_long_msg=True, **kwargs):
    message_result = Message(message)
    list_msg = message_result
    message_result = await msg_preprocesser(session, message_result)
    if not message_result:
        logger.warning(f"bot 要发送的消息 {message} 已被阻止/没东西")
        await session.send("[ERROR] BOT 即将发送的消息已被阻止/为空")
        return
    debug_prefix = "" if not debug else "[DEBUG] "
    if debug and not debugging():
        return
    msg = str(message_result)
    if msg[-1] in ["\n", "\r"]:
        msg = msg[:-1]
    tip_suffix = build_tip_suffix(msg, session, tips_percent) if tips else ""
    send_msg = debug_prefix + ("\n" if msg[0] != "\n" and at and linebreak and session.event.group_id is not None else "") + msg + tip_suffix
    # 太长的消息用聊天记录发送（群聊 1200、私聊 3000；聊天记录内单条消息最多 5000 字）
    fold_len = GROUP_MSG_FOLD_LEN if session.event.group_id is not None else PRIVATE_MSG_FOLD_LEN
    try:
        if merge_long_msg and get_msg_len(list_msg) > fold_len:
            nickname = await get_user_name(
                session.event.user_id,
                group_id=session.event.group_id,
                default="未知用户"
            )
            # 发送者信息只有折叠成聊天记录时才需要，避免普通回复每条都多一次 API 调用
            msg_dict = {
                "sender": await session.bot.api.get_group_member_info(group_id=session.event.group_id, user_id=session.self_id) if session.event.group_id else await session.bot.api.get_stranger_info(user_id=session.self_id)
            }
            return await send_forward_msg(
                session.bot,
                session.event,
                [
                    change_group_message_content(
                        msg_dict, chunk,
                        user_id=session.event.user_id,
                        nickname=nickname
                    )
                    for chunk in split_msg_chunks(send_msg.strip())
                ]
            )
    except ApiError:
        return
    msg_id = await session.send(send_msg, at_sender=at, **kwargs)
    add_to_open_cmd_msgs(session.event.message_id, msg_id)
    # from xme.plugins.commands.xme_user.classes.user import User
    # u: User = User.load(session.event.user_id)
    # if u is None:
    #     return

async def send_to_user(bot: NoneBot, user_id: int, message, raise_exception=False):
    """给单个用户发私聊消息。

    Args:
        bot (NoneBot): bot
        user_id (int): 用户 qq 号
        message (Message_T): 消息内容
    """
    try:
        await bot.send_private_msg(user_id=user_id, message=message)
    except Exception as e:
        SEND_LOGGER.warning(f'发消息给 {user_id} 失败: {e}')
        if raise_exception:
            raise

async def send_to_groups(bot: NoneBot, message, groups: list | tuple | None = None):
    """在 bot 所在所有群发消息

    Args:
        bot (NoneBot): bot
        message (Message_T): 消息内容
        groups (list | tuple | None)
    """
    if groups is None:
        groups = await bot.get_group_list()
    for group in groups:
        if isinstance(group, dict):
            g = group['group_id']
        else:
            g = group
        try:
            await bot.send_group_msg(group_id=g, message=message)
        except ActionFailed:
            continue