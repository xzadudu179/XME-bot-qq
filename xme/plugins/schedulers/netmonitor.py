"""网络流量采样与落盘：每 30 秒采一次整机网卡，每 5 分钟把分钟桶写入 data/net_stats.json。"""
import nonebot
from nonebot.log import logger

from xme.xmetools import netmonitor


@nonebot.scheduler.scheduled_job('cron', second='*/30')
async def sample_network():
    netmonitor.sample_system()


@nonebot.scheduler.scheduled_job('cron', minute='*/5')
async def flush_network():
    try:
        netmonitor.flush()
    except Exception as ex:
        logger.warning(f"网络统计落盘失败: {ex}")
