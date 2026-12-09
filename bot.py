#   ____________________________________________________________________________________________________
#  /   ______     ______     ______   ______     ______     __            ______     ______     ______  \
# /   /\  __ \   /\  ___\   /\__  _\ /\  == \   /\  __ \   /\ \          /\  ___\   /\  __ \   /\__  _\  \
# \   \ \  __ \  \ \___  \  \/_/\ \/ \ \  __<   \ \  __ \  \ \ \____     \ \ \____  \ \  __ \  \/_/\ \/   \
#  \   \ \_\ \_\  \/\_____\    \ \_\  \ \_\ \_\  \ \_\ \_\  \ \_____\     \ \_____\  \ \_\ \_\    \ \_\    \
#   \   \/_/\/_/   \/_____/     \/_/   \/_/ /_/   \/_/\/_/   \/_____/      \/_____/   \/_/\/_/     \/_/    /
#    \____________________________________________________________________________________________________/

#TODO Docker 更换datas位置

import os
# 防止线程问题 使用 Agg 而不是 tkagg
os.environ.setdefault("MPLBACKEND", "Agg")

import nonebot
from os import path
from xme.xmetools import colortools as c
# from xme.xmetools.filetools import backup_data_dir
# from xme.xmetools import jsontools
# from xme.plugins.commands.xme_user.classes.user import User, try_load
import random
# from xme.xmetools.debugtools import debug_msg
from nonebot.log import logger
import bot_variables
import config
import bot_init
# from xme.xmetools.msgtools import send_to_superusers
import asyncio
random.seed()
# from config import BOT_SETTINGS_PATH

def load_plugins_list(*args: list[str, str]):
    for arg in args:
        nonebot.load_plugins(arg[0], arg[1])

if __name__ == '__main__':
    random.seed()
    print("正在启动...")
    bot_init.saving_log(logger)
    bot_init.colorize_console_log()
    bot_init.setup_lib_log()
    nonebot.init(config)
    load_plugins_list(
        [path.join(path.dirname(__file__), 'xme', 'plugins', 'commands'), 'xme.plugins.commands'],
        [path.join(path.dirname(__file__), 'xme', 'plugins', 'event_parsers'), 'xme.plugins.event_parsers'],
        [path.join(path.dirname(__file__), 'xme', 'plugins', 'server_app'), 'xme.plugins.server_app'],
        [path.join(path.dirname(__file__), 'xme', 'plugins', 'schedulers'), 'xme.plugins.schedulers'],
        # [path.join(path.dirname(__file__), 'xme', 'plugins', 'manual'), 'xme.plugins.manual'],
    )

    bot_init.bot_init()
    # 初始化银河系地图
    # locations = jsontools.read_from_path(BOT_SETTINGS_PATH)["locations"]
    # GalaxyMap()

    # print("数据已备份至", backup_data_dir())
    bot_variables.currentpid = os.getpid()
    print(c.gradient_text("#a8ffc5","#66c7ff", text=f"当前 bot 运行进程 PID：{bot_variables.currentpid}"))
    loop = asyncio.get_event_loop()
    # loop.set_exception_handler(handle_exception)
    nonebot.run(loop=loop)