
# from nonebot.session import BaseSession
# from xme.xmetools import listtools as lt
from xme.xmetools import timetools as d
import json
import random
from typing import List, Optional, Tuple

# import random
# from typing import List, Optional, Tuple

def add_random_pair(
    pairs: List[List[int]],
    candidates: List[int],
    new_value: int
) -> Tuple[Optional[List[List[int]]], Optional[int]]:

    used_numbers = {num for pair in pairs for num in pair}
    unused = [n for n in candidates if n not in used_numbers]

    if unused == [new_value]:
        pairs.append([new_value, new_value])
        return pairs, -1

    if new_value in used_numbers:
        return None, None
    available = [n for n in unused if n != new_value]

    if not available:
        return None, None

    partner = random.choice(available)
    pairs.append([new_value, partner])
    return pairs, partner


def group_init(group_id: str) -> dict:
    """初始化且群组老婆信息

    Args:
        group_id (str): 群号

    Returns:
        dict: 群组老婆信息
    """
    days = d.curr_days()
    with open("./data/wife.json", 'r', encoding='utf-8') as file:
        wifeinfo = json.load(file)
    # debug_msg(days, wifeinfo[group_id]['days'], days > wifeinfo[group_id]['days'])
    if group_id not in wifeinfo or days > wifeinfo[group_id]['days']:
        wifeinfo[group_id] = {"days": days, "members": []}
        with open("./data/wife.json", 'w', encoding='utf-8') as file:
            file.write(json.dumps(wifeinfo))
    return wifeinfo

def find_pair_value(pairs, target):
    for a, b in pairs:
        if a == target:
            return b
        if b == target:
            return a
    return None

async def get_wife_id(group_id, user_id, get_members, can_gen=True):
    """查询用户的今日老婆；没有配对且 can_gen 为真时拉成员列表生成新配对。

    get_members 是异步的成员 id 获取函数，只在确实需要生成配对时调用，
    查看已有配对时不会白拉一次全群成员列表。

    Args:
        group_id (str): 群号
        user_id (int): 用户 id
        get_members: 异步函数，返回群成员 id 列表
        can_gen (bool, optional): 没有配对时是否生成. Defaults to True.

    Returns:
        int | str: 对方 id，或 "NO_WIFE" / "CANT_GEN"
    """
    w_info: dict = group_init(group_id)
    group_wife_info = w_info[group_id]
    ms = group_wife_info["members"]
    wife_id = find_pair_value(ms, user_id)
    if wife_id == user_id:
        return "NO_WIFE"
    if wife_id is not None:
        return wife_id
    if not can_gen:
        return "CANT_GEN"
    new_ms, wife_id = add_random_pair(ms, await get_members(), user_id)
    if new_ms is not None:
        with open("./data/wife.json", 'w', encoding='utf-8') as file:
            group_wife_info["members"] = new_ms
            file.write(json.dumps(w_info))
        if wife_id == -1:
            return "NO_WIFE"
        return wife_id
    return "NO_WIFE"


def change_wife(
    pairs: List[List[int]],
    candidates: List[int],
    user_id: int
) -> Optional[int]:
    old_pair = None
    for pair in pairs:
        if user_id in pair:
            old_pair = pair
            break
    if old_pair is None:
        return None

    old_wife = old_pair[1] if old_pair[0] == user_id else old_pair[0]
    pairs.remove(old_pair)
    used_numbers = {num for pair in pairs for num in pair}
    used_numbers.add(user_id)
    available = [
        n for n in candidates
        if n not in used_numbers and n != old_wife
    ]

    if len(available) <= 1:
        return None

    new_wife = random.choice(available)
    pairs.append([user_id, new_wife])
    return new_wife


async def change_wife_id(group_id, user_id, get_members):
    """给用户更换老婆并落盘，返回新老婆 id；没有可换对象时返回 None。

    get_members 是异步的成员 id 获取函数，只在需要换人时调用。
    """
    w_info = group_init(group_id)
    group_wife_info = w_info[group_id]
    ms = group_wife_info["members"]

    new_wife = change_wife(ms, await get_members(), user_id)
    if new_wife is None:
        return None

    with open("./data/wife.json", 'w', encoding='utf-8') as file:
        file.write(json.dumps(w_info))

    return new_wife
