import nonebot
from xme.xmetools.bottools import bot_call_action
import asyncio
import config
# from xme.xmetools.debugtools import debug_msg
from nonebot.log import logger
bot = nonebot.get_bot()

@nonebot.scheduler.scheduled_job('cron', hour='1')
async def send_like():
    """每天 1 点给好友点赞；避开 0 点的备份、报时与 /wife 高峰。"""
    for f in await bot.get_friend_list():
        logger.info(f"给 \"{f['nickname']}\" 点赞中")
        failed = True
        tried_times = 0
        if f['user_id'] == config.SELF_ID:
            continue
        while failed and tried_times < 10:
            try:
                await bot_call_action(bot, "send_like", user_id=f['user_id'], times=10)
                failed = False
            except Exception:
                logger.error("点赞失败，过五秒重新尝试")
                tried_times += 1
                await asyncio.sleep(5)