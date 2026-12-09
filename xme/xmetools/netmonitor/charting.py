"""网络流量图表：沿用 drawtools 的字体、配色与深色底，生成最近 24 小时流量图。"""
import math
from datetime import datetime
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt

from xme.xmetools.colortools import gradient_hex_color, hex_to_rgb
from xme.xmetools.drawtools import (
    BG_COLOR,
    FONT_COLOR,
    FONT_SIZE,
    GRID_COLOR,
    SEC_COLOR,
)
from xme.xmetools.filetools import has_file
from xme.xmetools.texttools import hash_text

from . import stats
from .formatting import format_bytes

IMAGE_FOLDER = "./data/images/temp/"
HOURS = 24
BIN_MINUTES = 5
CHART_VERSION = "netchart2"
# 与指令统计图同一套四色渐变，保持视觉一致
COLORS = [
    [channel / 255 for channel in hex_to_rgb(color)]
    for color in gradient_hex_color("#ffea75", "#75ff9e", "#4c58ff", "#ff7587", num_colors=4)
]
LEGEND_KWARGS = {
    "fontsize": 12,
    "facecolor": BG_COLOR,
    "edgecolor": SEC_COLOR,
    "labelcolor": FONT_COLOR,
    "loc": "best",
}


def _style_axis(ax, title: str, xlabel: str, ylabel: str) -> None:
    """套用指令统计图同款的坐标轴样式（深色底、青灰网格、浅色文字）。"""
    ax.set_facecolor(BG_COLOR)
    ax.set_title(title, fontsize=FONT_SIZE, color=FONT_COLOR)
    ax.set_xlabel(xlabel, fontsize=FONT_SIZE, color=FONT_COLOR)
    ax.set_ylabel(ylabel, fontsize=FONT_SIZE, color=FONT_COLOR)
    ax.tick_params(colors=FONT_COLOR)
    ax.grid(True, color=GRID_COLOR, linestyle="--", linewidth=1, alpha=0.7)
    for spine in ax.spines.values():
        spine.set_color(GRID_COLOR)


def generate_network_chart(
        image_folder: str = IMAGE_FOLDER,
        hours: int = HOURS,
        bin_minutes: int = BIN_MINUTES,
):
    """生成最近 hours 小时的网络流量图；没有数据时返回 None。

    Returns:
        str | None: 图片路径，或没有可画的数据时 None
    """
    points = stats.MONITOR.timeseries(hours=hours, bin_minutes=bin_minutes)
    if not points or not any(point.rx or point.tx or point.api_count for point in points):
        return None
    cache_key = repr([
        (point.at, point.rx, point.tx, point.api_count, round(point.api_lat_max, 3))
        for point in points
    ]) + f"{hours}:{bin_minutes}:{CHART_VERSION}"
    Path(image_folder).mkdir(parents=True, exist_ok=True)
    image_path = str(Path(image_folder) / f"network-{hash_text(cache_key)}.png")
    if has_file(image_path):
        return image_path

    times = [datetime.fromtimestamp(point.at) for point in points]
    rx_mib = [point.rx / 1048576 for point in points]
    tx_mib = [point.tx / 1048576 for point in points]
    counts = [point.api_count for point in points]
    latencies = [
        point.api_lat_max if point.api_count else math.nan
        for point in points
    ]

    fig, (ax_traffic, ax_api) = plt.subplots(
        2, 1, figsize=(14, 9), facecolor=BG_COLOR,
        constrained_layout=True, sharex=True)
    _style_axis(ax_traffic, f"整机网络流量（每 {bin_minutes} 分钟）", "", f"MiB / {bin_minutes} 分钟")
    ax_traffic.plot(times, rx_mib, color=COLORS[0], linewidth=1.6, label="↓ 下载")
    ax_traffic.plot(times, tx_mib, color=COLORS[1], linewidth=1.6, label="↑ 上传")
    ax_traffic.tick_params(labelbottom=False)
    ax_traffic.legend(**LEGEND_KWARGS)

    _style_axis(ax_api, "OneBot API 调用与最大耗时", "时间", "调用次数")
    count_line, = ax_api.plot(
        times, counts, color=COLORS[2], linewidth=1.4, label="API 调用次数")
    ax_api.fill_between(times, counts, 0, color=COLORS[2], alpha=0.18)
    ax_latency = ax_api.twinx()
    _style_axis(ax_latency, "", "", "最大耗时（s）")
    ax_latency.grid(False)
    latency_line, = ax_latency.plot(
        times, latencies, color=COLORS[3], linewidth=1.6,
        marker="o", markersize=2.5, label="最大耗时")
    ax_latency.legend([count_line, latency_line], ["API 调用次数", "最大耗时"], **LEGEND_KWARGS)

    ax_api.xaxis.set_major_locator(mdates.HourLocator(interval=3))
    ax_api.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))

    total = stats.MONITOR.summary(hours)
    average = total.api_lat_sum / total.api_count if total.api_count else 0.0
    fig.suptitle(
        f"最近 {hours} 小时网络流量  ｜  整机 ↓{format_bytes(total.sys_rx)} / ↑{format_bytes(total.sys_tx)}  ｜  "
        f"API {total.api_count:,} 次 / 平均 {average:.2f}s",
        fontsize=FONT_SIZE, color=FONT_COLOR)

    fig.savefig(image_path, dpi=150, bbox_inches="tight", facecolor=BG_COLOR)
    plt.close(fig)
    return image_path
