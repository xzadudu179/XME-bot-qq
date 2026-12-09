import json
import shlex
import warnings
from datetime import timedelta
from typing import Union, Optional, Iterable, Callable, Type
from nonebot import permission as perm
from nonebot.command import Command, CommandManager, CommandSession
from nonebot.typing import CommandName_T, CommandHandler_T, Patterns_T, PermissionPolicy_T
from nonebot.plugin import Plugin
from xme.xmetools.msgtools import send_to_superusers, send_session_msg
from character import get_message
from bot_variables import command_msgs
from traceback import format_exc
from xme.xmetools.dicttools import set_value
from xme.xmetools.cmdtools import clean_cmd_msgs
from xme.xmetools.texttools import escape_cq
from nonebot.command import _FinishException
import functools
# from xme.xmetools.debugtools import debug_msg
from nonebot.log import logger
import time
from pathlib import Path

# 运行中的指令会话计数 {指令名: 会话数}（watchdog 收到 Ctrl+C 时据此要求二次确认与展示；best-effort 落盘）
_ACTIVE_SESSIONS_FILE = Path("./data/.nb_active_sessions")
_active_sessions: dict[str, int] = {}


def _bump_active_sessions(name: str, delta: int) -> None:
    """增/减某指令的运行中会话数并落盘为 JSON（单事件循环内调用，计数无并发问题）。"""
    count = max(0, _active_sessions.get(name, 0) + delta)
    if count:
        _active_sessions[name] = count
    else:
        _active_sessions.pop(name, None)
    try:
        Path("./data").mkdir(exist_ok=True)
        _ACTIVE_SESSIONS_FILE.write_text(
            json.dumps(_active_sessions, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
from xme.xmetools.dbtools import DATABASE

class PluginCallData:
    def __init__(
            self,
            name: str,
            call_time: float,
            from_user_id: int,
            call_group: str,
            success: bool,
            time_cost: float,
            db_id: int = -1,
            args: str = "",
        ):
        self.name = name
        self.call_time = call_time
        self.from_user_id = from_user_id
        self.call_group = call_group if call_group is not None else -1
        self.success = success
        self.time_cost = time_cost
        self.id = db_id
        self.args = args
    @classmethod
    def get_table_name(cls):
        return PluginCallData.__name__

    def __str__(self):
        return f"id:{self.id}, name: {self.name}, calltime: {self.call_time}, from: {self.from_user_id}, group: {self.call_group}, success: {self.success}, time_cost: {self.time_cost}, args: \"{self.args}\""

    @staticmethod
    def get_datas(since: float | None = None):
        """读取指令统计（完整保留、不删任何记录）；since 给定时只取
        call_time >= since 的记录（参数化），供 /status 免全表加载。"""
        if since is None:
            rows = DATABASE.exec_query(f"SELECT * FROM {PluginCallData.get_table_name()}", dict_data=True)
        else:
            rows = DATABASE.exec_query(
                f"SELECT * FROM {PluginCallData.get_table_name()} WHERE call_time >= ?",
                (since,), dict_data=True)
        return [PluginCallData.form_dict(d) for d in rows]

    @staticmethod
    def get_last_call_times() -> dict[str, float]:
        """统计各群最后一次调用时间，返回 群号(字符串) -> 最后调用时间戳；
        从未有调用记录的群不在结果中，群号统一转为字符串方便比较。"""
        rows = DATABASE.exec_query(
            f"SELECT call_group, MAX(call_time) AS last_call FROM {PluginCallData.get_table_name()} GROUP BY call_group",
            dict_data=True)
        return {str(d["call_group"]): d["last_call"] for d in rows}

    def save(self):
        self.id = DATABASE.save_to_db(self)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "call_time": self.call_time,
            "from_user_id": self.from_user_id,
            "call_group": self.call_group,
            "success": self.success,
            "time_cost": self.time_cost,
            "id": self.id,
            "args": self.args,
        }

    @staticmethod
    def get(db_id: int) -> 'PluginCallData':
        result = DATABASE.load_class(select_keys=(db_id,), query="SELECT * FROM {table_name} WHERE id = ?", cl=PluginCallData)
        if result is None:
            return None
        return result

    @staticmethod
    def form_dict(data: dict) -> 'PluginCallData':
        # logger.info(f"{data=}")
        return PluginCallData(
            name=data["name"],
            call_time=data["call_time"],
            from_user_id=data["from_user_id"],
            call_group=data["call_group"],
            success=data["success"],
            time_cost=data["time_cost"],
            db_id=data["id"]
        )

def record_plugin_call(
        name: str,
        from_user_id: int,
        call_group: Union[int, str, None] = None,
        success: bool = True,
        time_cost: float = 0.0,
        args: str = "",
        call_time: Optional[float] = None,
    ) -> PluginCallData:
    """手动记录一次插件调用数据并入库，返回生成的 PluginCallData；
    call_time 缺省取当前时间，call_group 为 None 时记为 -1（私聊）。"""
    data = PluginCallData(
        name,
        call_time=call_time if call_time is not None else time.time(),
        from_user_id=from_user_id,
        call_group=call_group,
        success=success,
        time_cost=time_cost,
        args=args,
    )
    logger.info(f"存储指令调用数据：{data.to_dict()}")
    data.save()
    return data

def record_user_call(user_id):
    from xme.plugins.commands.xme_user.classes.user import User, try_load
    user = try_load(user_id)
    if user is not None:
        user.record_call()

def on_command(
    name: Union[str, CommandName_T],
    *,
    aliases: Union[Iterable[str], str] = (),
    patterns: Patterns_T = (),
    permission: Union[PermissionPolicy_T, Iterable[PermissionPolicy_T]] = ...,
    only_to_me: bool = True,
    privileged: bool = False,
    shell_like: bool = False,
    expire_timeout: Optional[timedelta] = ...,
    run_timeout: Optional[timedelta] = ...,
    session_class: Optional[Type[CommandSession]] = None
) -> Callable[[CommandHandler_T], CommandHandler_T]:
    """
    Decorator to register a function as a command.

    :param name: command name (e.g. 'echo' or ('random', 'number'))
    :param aliases: aliases of command name, for convenient access
    :param patterns: custom regex pattern for the command.
           Please use this carefully. Abuse may cause performance problem.
           Also, Please notice that if a message is matched by this method,
           it will use the full command as session current_arg.
    :param permission: permission required by the command
    :param only_to_me: only handle messages to me
    :param privileged: can be run even when there is already a session
    :param shell_like: use shell-like syntax to split arguments
    :param expire_timeout: will override SESSION_EXPIRE_TIMEOUT if provided
    :param run_timeout: will override SESSION_RUN_TIMEOUT if provided
    :param session_class: session class
    """
    real_permission = perm.aggregate_policy(permission) \
        if isinstance(permission, Iterable) else permission

    def deco(func: CommandHandler_T) -> CommandHandler_T:
        if not isinstance(name, (str, tuple)):
            raise TypeError('the name of a command must be a str or tuple')
        if not name:
            raise ValueError('the name of a command must not be empty')
        if session_class is not None and not issubclass(session_class,
                                                        CommandSession):
            raise TypeError(
                'session_class must be a subclass of CommandSession')

        cmd_name = (name,) if isinstance(name, str) else name
        @functools.wraps(func)
        async def wrapper(session: CommandSession, *args, **kwargs):
            start = time.monotonic()
            call_time = time.time()
            success = False
            _bump_active_sessions(cmd_name[0], 1)
            # 清理指令消息绑定
            clean_cmd_msgs()
            if session.event.message_id is not None:
                # 暂停会话续跑时 wrapper 会再次执行，事件固定后命中同一 key：
                # 已登记条目原样保留（否则 ids 会被清空），只登记新指令消息
                command_msgs.setdefault(session.event.message_id, {
                    "ids": [],
                    "time": call_time,
                    # 私聊为 None 和 userid
                    "open": f"{session.event.group_id}{session.event.user_id}"
                })
            result = None
            try:
                arg = session.current_arg
                result = await func(session, *args, **kwargs)
                success = True
                return result
            except _FinishException:
                success = True
                return result
            except TimeoutError:
                pass
            except Exception:
                logger.error(f"Command {cmd_name[0]} failed")
                try:
                    # 异常文本常回显用户输入（URL/文件名等），发群部分须 CQ 转义
                    msg = get_message("config", "unknown_error", ex=escape_cq(format_exc()))
                    await send_session_msg(session, msg)
                    await send_to_superusers(session.bot, msg + f"\n来自群 {session.event.group_id}，调用者 {session.event.user_id}")
                except Exception:
                    pass
                raise
            finally:
                record_user_call(session.event.user_id)
                _bump_active_sessions(cmd_name[0], -1)
                if cmd_name[0] == "test":
                    logger.warning("test 指令，不记录 plugin call")
                    return result
                cost = time.monotonic() - start
                record_plugin_call(
                    cmd_name[0],
                    from_user_id=session.event.user_id,
                    call_group=session.event.group_id,
                    success=success,
                    time_cost=cost,
                    args=arg.strip() if arg is not None else "",
                    call_time=call_time,
                )
                if session.event.message_id is not None:
                    set_value(session.event.message_id, "open", search_dict=command_msgs, set_method=lambda _: False)
                    # command_msgs[session.event.message_id]["open"] = False
                # return result

        cmd = Command(name=cmd_name,
                      func=wrapper,
                      only_to_me=only_to_me,
                      privileged=privileged,
                      permission=real_permission,
                      expire_timeout=expire_timeout,
                      run_timeout=run_timeout,
                      session_class=session_class)

        if shell_like:

            async def shell_like_args_parser(session: CommandSession):
                try:
                    session.state['argv'] = shlex.split(session.current_arg) if \
                        session.current_arg else []
                except ValueError:
                    # 如果引号未闭合，将整个参数作为单个字符串
                    session.state['argv'] = [session.current_arg] if session.current_arg else []

            cmd.args_parser_func = shell_like_args_parser

        if Plugin.GlobalTemp.now_within_plugin:
            Plugin.GlobalTemp.commands.append((cmd, aliases, patterns))
        else:
            CommandManager.add_command(cmd_name, cmd)
            CommandManager.add_aliases(aliases, cmd)
            CommandManager.add_patterns(patterns, cmd)
            warnings.warn('defining command_handler outside a plugin is deprecated '
                          'and will not be supported in the future')

        func.args_parser = cmd.args_parser

        return func

    return deco