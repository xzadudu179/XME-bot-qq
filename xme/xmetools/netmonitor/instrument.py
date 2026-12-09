"""网络指标的外部接入：整机网卡采样、OneBot API 包装、reqtools HTTP 记录。"""
import time
from typing import Any

import psutil
from nonebot.log import logger

from . import stats

# 单次 API 参数/响应的估算上限，防止异常大对象拖慢统计本身
MAX_ESTIMATE_BYTES = 32 * 1024 * 1024
# 回环与容器虚拟网卡不计入整机流量；tun/tap/wg 可能承载真实出口流量，保留
_IGNORED_IFACE_PREFIXES = ("docker", "veth", "br-", "virbr")


def _system_counters() -> tuple[int, int]:
    """整机外部网卡的累计收发字节；排除回环与容器虚拟网卡。

    统计不到任何外部网卡时（比如只有回环的测试环境）回落到 psutil 的总计数。
    """
    try:
        per_nic = psutil.net_io_counters(pernic=True)
    except Exception as ex:
        logger.debug(f"读取网卡计数失败: {ex}")
        return 0, 0
    rx = tx = 0
    for name, counters in per_nic.items():
        if name == "lo" or name.startswith(_IGNORED_IFACE_PREFIXES):
            continue
        rx += counters.bytes_recv
        tx += counters.bytes_sent
    if rx == 0 and tx == 0:
        try:
            total = psutil.net_io_counters()
        except Exception:
            return 0, 0
        rx, tx = total.bytes_recv, total.bytes_sent
    return rx, tx


def estimate_bytes(value: Any) -> int:
    """估算对象的网络字节数，避免为统计做完整 json.dumps。

    容器逐层展开，字符串/字节只取长度；超过 MAX_ESTIMATE_BYTES 立刻停止。
    """
    total = 0
    stack = [value]
    while stack and total < MAX_ESTIMATE_BYTES:
        item = stack.pop()
        if isinstance(item, str):
            total += len(item)
        elif isinstance(item, (bytes, bytearray)):
            total += len(item)
        elif isinstance(item, dict):
            for key, val in item.items():
                total += len(str(key)) + 2
                stack.append(val)
        elif isinstance(item, (list, tuple, set)):
            stack.extend(item)
        elif isinstance(item, (int, float, bool)) or item is None:
            total += 8
        else:
            # MessageSegment 等对象：实际发出去的 CQ 码/文本就在 str() 里
            total += len(str(item))
    return min(total, MAX_ESTIMATE_BYTES)


def _safe_record_api(action: str, latency: float, request_bytes: int,
                     response_bytes: int, success: bool) -> None:
    """记录 API 指标；统计失败不能影响真实调用。"""
    try:
        stats.MONITOR.record_api(action, latency, request_bytes, response_bytes, success)
    except Exception as ex:
        logger.debug(f"记录 API 网络指标失败: {ex}")


def record_api(action: str, latency: float, request_bytes: int = 0,
               response_bytes: int = 0, success: bool = True) -> None:
    """记录一次 OneBot API 调用（对外安全包装）。"""
    _safe_record_api(action, latency, request_bytes, response_bytes, success)


def record_http(url: str, latency: float, down_bytes: int = 0,
                up_bytes: int = 0, success: bool = True) -> None:
    """记录一次 HTTP 请求；统计失败不能影响真实请求。"""
    try:
        stats.MONITOR.record_http(url, latency, down_bytes, up_bytes, success)
    except Exception as ex:
        logger.debug(f"记录 HTTP 网络指标失败: {ex}")


def sample_system(now: float | None = None) -> None:
    """采样整机网卡计数；统计失败不能影响调度器。"""
    try:
        rx, tx = _system_counters()
        stats.MONITOR.add_system_sample(now, rx, tx)
    except Exception as ex:
        logger.debug(f"采样网络流量失败: {ex}")


def init() -> None:
    """提前加载历史数据；不调用也会在首次记录时懒加载。"""
    stats.MONITOR.load()


def flush() -> None:
    """落盘网络统计；失败由调用方记录。"""
    stats.MONITOR.flush()


def install_api_monitor(bot) -> None:
    """给 OneBot API 入口套一层统计，重复调用无副作用。

    包装 bot.api.call_action（bot.call_action 与 bot.api.xxx 最终都会走到这里），
    只记录耗时与估算字节，不改变返回值/异常。
    """
    api = bot.api
    if api.__dict__.get("_xme_netmonitor_installed"):
        return
    original = api.call_action

    async def monitored(action, **params):
        started = time.perf_counter()
        try:
            request_bytes = estimate_bytes(params)
        except Exception:
            request_bytes = 0
        try:
            result = await original(action, **params)
        except Exception:
            _safe_record_api(action, time.perf_counter() - started, request_bytes, 0, False)
            raise
        try:
            response_bytes = estimate_bytes(result)
        except Exception:
            response_bytes = 0
        _safe_record_api(action, time.perf_counter() - started, request_bytes, response_bytes, True)
        return result

    api.call_action = monitored
    api.__dict__["_xme_netmonitor_installed"] = True
