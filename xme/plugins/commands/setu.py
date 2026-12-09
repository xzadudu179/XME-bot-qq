from nonebot import CommandSession
from xme.xmetools.plugintools import on_command
from xme.xmetools import reqtools
from character import get_message
from xme.xmetools.doctools import CommandDoc
# from xme.xmetools.debugtools import debug_msg
from nonebot.log import logger
import random
from xme.xmetools.msgtools import send_session_msg, gif_msg
random.seed()

alias = ["涩图", "setu", "色图" ]
__plugin_name__ = 'setu'

__plugin_usage__= CommandDoc(
    name=__plugin_name__,
    desc=get_message("plugins", __plugin_name__, 'desc'),
    # desc='涩图？',
    introduction=get_message("plugins", __plugin_name__, 'introduction'),
    # introduction='返回一张涩图？',
    usage='',
    permissions=["无"],
    alias=alias
)
PATH_179 = r"./data/images/179"
@on_command(__plugin_name__, aliases=alias, only_to_me=False, permission=lambda _: True)
async def setu(session: CommandSession):
    image_name = "彩虹蟑螂"
    # image = "[CQ:image,file=https://image.179.life/images/rainbow_cockroach.gif]"
    image = await gif_msg("./static/img/rainbow_cockroach.gif")
    await send_session_msg(session, get_message("plugins", __plugin_name__, 'not_setu_msg', image_name=image_name, image=image), tips=True)
    # await send_msg(session, "哪有涩图，XME找不到涩图呜，但是有彩虹蟑螂！\n[CQ:image,file=https://image.179.life/images/rainbow_cockroach.gif]")


class ImageData:
    def __init__(self, title, url, pid, author, tags):
        self.title = title
        self.url = url
        self.pid = pid
        self.author = author
        self.tags = tags
async def fetch_image_data(url):
    data = await reqtools.fetch_data(url)
    if data.get('error'):
        logger.error(f"Error: {data['error']}")
        return None

    image_data = data['data'][0]
    return ImageData(
        title=image_data['title'],
        url=image_data['urls']['small'],
        pid=image_data['pid'],
        author=image_data['author'],
        tags=image_data['tags']
    )

