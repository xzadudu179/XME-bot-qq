"""把网络汇总渲染成 /status 展示的文本。"""
from datetime import datetime

from . import stats


def format_bytes(value: int | float) -> str:
    """把字节数格式化为人类可读的 B/KiB/MiB/GiB/TiB。"""
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TiB"


def _format_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%m-%d %H:%M")


def _format_short_bytes(value: int | float) -> str:
    """紧凑字节格式（用于逐小时序列）：0 / 500 / 1.5K / 20M / 1.2G。"""
    size = float(value)
    for unit in ("", "K", "M", "G", "T"):
        if size < 1024 or unit == "T":
            if unit == "":
                return f"{int(size)}"
            text = f"{size:.1f}".rstrip("0").rstrip(".")
            return f"{text}{unit}"
        size /= 1024
    return f"{size:.1f}T"


def _format_hour(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%m-%d %H 时")


def _top_actions(actions: list[tuple[str, int]]) -> str:
    """把 top 动作拼成「；名称 N、名称 N」后缀，无动作时返回空串。"""
    if not actions:
        return ""
    return "；" + "、".join(f"{action} {count:,}" for action, count in actions[:3])


def format_stats() -> str:
    """生成 /status 展示的网络流量摘要；完全没有数据时返回空串。"""
    total = stats.MONITOR.summary(24)
    recent = stats.MONITOR.summary(1)
    if not (total.sys_rx or total.sys_tx or total.api_count or total.http_count):
        return ""
    lines = ["", "=== 网络流量（最近 24 小时） ==="]
    if total.sys_rx or total.sys_tx:
        lines.append(f"- 整机：↓ {format_bytes(total.sys_rx)} / ↑ {format_bytes(total.sys_tx)}")
        peaks = []
        if total.peak_rx_at is not None:
            peaks.append(f"↓ {format_bytes(total.peak_rx)}/s（{_format_time(total.peak_rx_at)}）")
        if total.peak_tx_at is not None:
            peaks.append(f"↑ {format_bytes(total.peak_tx)}/s（{_format_time(total.peak_tx_at)}）")
        if peaks:
            lines.append("- 峰值：" + "，".join(peaks))
    if total.api_count:
        average = total.api_lat_sum / total.api_count
        lines.append(f"- OneBot API：{total.api_count:,} 次，平均 {average:.2f}s（最大 {total.api_lat_max:.2f}s），"
                     f"失败 {total.api_fail:,} 次，约 ↓ {format_bytes(total.api_in)} / ↑ {format_bytes(total.api_out)}")
    if total.http_count:
        average = total.http_lat_sum / total.http_count
        upload = f" / ↑ {format_bytes(total.http_up)}" if total.http_up else ""
        lines.append(f"- HTTP（reqtools）：{total.http_count:,} 次，↓ {format_bytes(total.http_down)}{upload}，"
                     f"平均 {average:.2f}s（最大 {total.http_lat_max:.2f}s），失败 {total.http_fail:,} 次")
    recent_parts = []
    if recent.sys_rx or recent.sys_tx:
        recent_parts.append(f"↓ {format_bytes(recent.sys_rx)} / ↑ {format_bytes(recent.sys_tx)}")
    if recent.api_count:
        recent_parts.append(f"API {recent.api_count:,} 次")
    if recent.http_count:
        recent_parts.append(f"HTTP {recent.http_count:,} 次")
    if recent_parts:
        lines.append("- 最近 1 小时：" + "，".join(recent_parts))
    series = stats.MONITOR.hourly_series(6)
    if any(rx or tx for _, rx, tx, _ in series):
        slots = " ｜ ".join(
            f"{datetime.fromtimestamp(timestamp).strftime('%H')}时 "
            f"{_format_short_bytes(rx)}/{_format_short_bytes(tx)}"
            for timestamp, rx, tx, _ in series
        )
        lines.append("- 近 6 小时（↓/↑）：" + slots)
    traffic_hour = total.busiest_hour_at if (total.sys_rx or total.sys_tx) else None
    api_hour = total.api_busiest_hour_at if total.api_busiest_hour_count else None
    if traffic_hour is not None and traffic_hour == api_hour:
        detail = _top_actions(total.api_busiest_hour_actions)
        lines.append(
            f"- 最忙时段：{_format_hour(traffic_hour)}"
            f"（↓ {format_bytes(total.busiest_hour_rx)} / ↑ {format_bytes(total.busiest_hour_tx)}，"
            f"API {total.api_busiest_hour_count:,} 次{detail}）"
        )
    else:
        if traffic_hour is not None:
            lines.append(
                f"- 流量最高：{_format_hour(traffic_hour)}"
                f"（↓ {format_bytes(total.busiest_hour_rx)} / ↑ {format_bytes(total.busiest_hour_tx)}，"
                f"API {total.busiest_hour_api:,} 次）"
            )
        if api_hour is not None:
            detail = _top_actions(total.api_busiest_hour_actions)
            lines.append(
                f"- API 最高：{_format_hour(api_hour)}"
                f"（{total.api_busiest_hour_count:,} 次{detail}）"
            )
    return "\n".join(lines) + "\n"
