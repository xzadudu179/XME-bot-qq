"""网络 I/O 监视（包入口）：记录、采样与展示接口。

数据在内存里按分钟累加，由 xme.plugins.schedulers.netmonitor 每 30 秒采样整机
网卡、每 5 分钟落盘到 data/net_stats.json；/status 通过 format_stats() 展示最近
24 小时的流量。
"""
from . import stats
from .buckets import NetBucket, NetSummary
from .formatting import format_stats
from .instrument import (
    estimate_bytes,
    flush,
    init,
    install_api_monitor,
    record_api,
    record_http,
    sample_system,
)
from .stats import NetworkMonitor


def get_monitor() -> NetworkMonitor:
    """返回进程内共享的网络监视器。"""
    return stats.MONITOR


def render_chart():
    """渲染最近 24 小时网络流量图；没有数据时返回 None。

    图表依赖 matplotlib，延迟到真正渲染时再 import，避免 reqtools 等模块
    在启动期被拖入绘图库。
    """
    from .charting import generate_network_chart

    return generate_network_chart()


__all__ = [
    "NetBucket",
    "NetSummary",
    "NetworkMonitor",
    "estimate_bytes",
    "flush",
    "format_stats",
    "get_monitor",
    "init",
    "install_api_monitor",
    "record_api",
    "record_http",
    "render_chart",
    "sample_system",
]
