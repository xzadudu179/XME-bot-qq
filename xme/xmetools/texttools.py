import re
import traceback
from pypinyin import lazy_pinyin
from pypinyin.constants import PINYIN_DICT
import itertools
import base64
from nonebot import Message
# import jieba.posseg as pseg
import jieba
import unicodedata
import string
import hashlib
from urllib.parse import urlparse
from difflib import SequenceMatcher
from opencc import OpenCC
import enchant
from nonebot.log import logger
import cn2an
d = enchant.Dict("en_US")

def pinyin_sort_key(text: str) -> str:
    """拼音排序键：中文转拼音，其余字符（英文字母/数字/符号）原样保留，统一转小写。

    用于把指令名、插件名这类中英混排的字符串按「字母序、大小写同级」排序。
    """
    return "".join(lazy_pinyin(text)).lower()

def t2s(text):
    cc = OpenCC('t2s')
    return cc.convert(text)

# 消息里一个完整的 CQ 码段（到最近的 ] 为止），切分时保留分隔符
CQ_CODE_PATTERN = re.compile(r"(\[CQ:[^\]]*\])")


def strip_cq(text: str) -> str:
    """去掉文本里的 CQ 码段（图片/文件/表情/at 等），只留纯文本。

    风控只应分析真实文本：CQ 段（尤其 base64 内联图）对文本风控没有意义，
    还会让请求体积暴涨（超长文本会被切成几十个分块）导致风控返回空结果。
    """
    return CQ_CODE_PATTERN.sub("", text or "")


def messy_string_keep_cq(text: str, temperature: float = 50) -> str:
    """对文本做混乱处理，但 CQ 码段原样保留。

    CQ 码（尤其 base64 内联图片）里插入乱码会让 OneBot 无法再解析成消息段，
    整条消息退化成超长纯文本；这里按 CQ 码切段，只混乱文本部分，
    CQ 码按原顺序拼回。

    Args:
        text (str): 输入文本，可以包含 CQ 码
        temperature (float): 混乱程度 (0 ~ 100)

    Returns:
        str: 混乱后的文本
    """
    from .randtools import messy_string
    parts = CQ_CODE_PATTERN.split(text or "")
    # 带捕获组切分：偶数下标是文本，奇数下标是 CQ 码
    return "".join(
        part if i % 2 else messy_string(part, temperature)
        for i, part in enumerate(parts)
    )


# 内容型 CQ 段（转发时保留）：图片与各类表情（face/emoji 为传统表情，
# marketface 商城表情、bface/sface 原创/小表情）
CQ_CONTENT_TYPES = ("image", "face", "emoji", "marketface", "bface", "sface")


def to_forwardable_message(text: str) -> str:
    """把消息整理成可直接转发/发给别人的形式：只保留图片、表情与纯文本。

    依赖原会话上下文的段（reply 引用、at 提及、file/forward/gift 等）一律去掉——
    转发后它们要么失去意义、要么误触他人（如 at 会打扰被提及者）。
    采用"白名单保留"而非"黑名单删除"：未知/新出现的 CQ 段默认被丢弃，
    避免将来新增的类型带着上下文信息漏进转发消息（要保留新类型只需加进
    CQ_CONTENT_TYPES）。
    注意：结果可能为空（原消息只有 reply/at 等段）——调用方需自行判断能否发送。
    """
    keep = "|".join(CQ_CONTENT_TYPES)
    # 段名后必须紧跟 , 或 ] 才算命中保留类型，避免 image 误配 image_xxx 之类
    return re.sub(rf"\[CQ:(?!(?:{keep})[,\]])[^\]]*\]", "", text or "")


async def text_moderations(text: str, timeout: float | None = None):
    """请求 GLM 文本风控；timeout 为本次请求的总超时秒数（缺省用 glm_api_request 默认）。"""
    from xme.xmetools.reqtools import glm_api_request
    text = strip_cq(text)
    if not text.strip():
        # 剥离 CQ 段后没有可送审的文本（纯图片/表情消息）：不发请求，
        # 返回空结果集，由 analyze_risk 按「未被标记」放行
        return {"result_list": []}
    new_objects = []
    if len(text) > 2000:
        # raise ValueError("文本长度不能大于 2000")
        texts = split_text_overlap(text)
        texts = [{"type": "text", "text": t} for t in texts]
        new_objects += texts
    else:
        new_objects.append({
            "type": "text",
            "text": text
        })
    response = await glm_api_request("/paas/v4/moderations", _input=new_objects, timeout=timeout)
    return response

async def object_moderations(objects: list[dict]):
    from xme.xmetools.reqtools import glm_api_request
    new_objects = []
    for o in objects:
        if o["type"] != "text":
            new_objects.append(o)
            continue
        if len(o["text"]) <= 2000:
            new_objects.append(o)
            continue
        texts = split_text_overlap(o["text"])
        texts = [{"type": "text", "text": t} for t in texts]
        new_objects += texts
    logger.info(f"检测风险：{new_objects}")
    response = await glm_api_request("/paas/v4/moderations", _input=new_objects)
    return response

def split_text_overlap(text: str, max_length: int = 2000, overlap: int = 500):
    step = max_length - overlap
    return [
        text[i:i + max_length]
        for i in range(0, len(text), step)
    ]

def no_except_cn2an(content: str, *args,**kwargs):
    try:
        return cn2an.cn2an(content, *args, **kwargs)
    except Exception:
        return content

def is_url(text: str) -> bool:
    try:
        result = urlparse(text)
        return all([result.scheme, result.netloc])
    except Exception:
        return False

def has_url(text: str) -> bool:
    for token in text.split():
        try:
            parsed = urlparse(token)
            if parsed.scheme in ("http", "https") and parsed.netloc:
                return True
        except Exception:
            continue
    return False

def is_valid_english_word(word: str) -> bool:
    return d.check(word)

# 无音调拼音音节表：中文语境下用户会把 ai / en / hao 这类拼音当词打出来，
# 判定「普通词」时它们要算进去。表从 pypinyin 自带字典推导，不用手工维护。
PINYIN_SYLLABLES = frozenset(
    "".join(c for c in unicodedata.normalize("NFD", syllable.strip())
            if not unicodedata.combining(c))
    for pinyins in PINYIN_DICT.values() for syllable in pinyins.split(",")
)

def is_common_word(text: str) -> bool:
    """判断一个词是不是中英文里的普通词

    英文查 enchant 词典；中文查 jieba 词典（词典未收录、但分词后仍是一个词的
    中文串，如「色图」也算）；能当拼音打的拉丁串（ai / en / hao）算中文词。

    Args:
        text (str): 待判断的词（只判第一个词时由调用方自己切）

    Returns:
        bool: 是否是普通词
    """
    text = (text or "").strip()
    if not text:
        return False
    if is_valid_english_word(text) or text.lower() in PINYIN_SYLLABLES:
        return True
    return jieba.get_FREQ(text) is not None or (
        len(text) >= 2 and all(is_chinese(c) for c in text) and len(jieba.lcut(text)) == 1
    )

async def get_image_files_from_message(bot, msg):
    images = [(await bot.get_image(file=image))["file"] for image in re.findall(r"\[CQ:image,(?![^\]]*emoji_id=)[^\]]*?file=([^,]+),", msg)]
    return images

async def get_images_from_message(bot, msg):
    cqs = re.findall(r"\[CQ:image,(?![^\]]*emoji_id=)[^\]]*file=[^\]]*?\]", msg)
    matches = re.findall(r"\[CQ:image,(?![^\]]*emoji_id=)[^\]]*?file=([^,]+),", msg)
    images = [(await bot.get_image(file=image)) for image in matches]
    return images, cqs

# 图片在上下文里的占位文本格式（生产者与识别者成对，改格式只需改这一处）
IMAGE_PLACEHOLDER_RE = re.compile(r"\[图片[^\]]*\]")


def image_placeholder(image_cq: str) -> str:
    """图片段在上下文里的占位文本（同一张图用 CQ 码哈希保持稳定、便于去重）。"""
    return f"[图片{hash_text(image_cq)}]"

# async def get_files_from_message(bot, msg):
#     cqs = re.findall(r"\[CQ:file,[^\]]*\]", msg)
#     matches = re.findall(r"\[CQ:file,[^\]]*?file=([^,]+),[^\]]*?file_id=([^,]+),", msg)
#     files = [
#         await bot.get_file(file=file, file_id=file_id)
#         for file, file_id in matches
#     ]
#     return files, cqs

def only_positional_fields(s: str) -> str:
    return re.sub(r"{(\d+)}", r"{{\1}}", s)

def replace_formatted(s: str, **formats):
    result = s
    for k, v in formats.items():
        result = result.replace("{" + k + "}", str(v))

    return result

def escape_cq(text: str) -> str:
    """转义文本中的 CQ 码特殊字符（& → &amp;、[ → &#91;、] → &#93;，按此顺序），
    使其经 OneBot 发送时只呈现为字面文本、不被解析成消息段。
    用户可控文本拼进待发送字符串前必须经过本函数。
    """
    return str(text).replace("&", "&amp;").replace("[", "&#91;").replace("]", "&#93;")

def protect_special_word_and_quoted_text(text, tag='nz'):
    """
    将引号内的内容替换为占位符，并注册为 jieba 词典词，以及忽略自带词典
    返回：新文本 + 占位符映射表
    """
    mapping = {}

    def repl(match):
        content = match.group(0)
        key = f"__QUOTE_{len(mapping)}__"
        mapping[key] = content
        jieba.add_word(key, tag=tag)  # 强制词性：nz / n / x 都行
        return key

    from character import get_character_item
    jieba.add_word(get_character_item("bot_info", "name"), tag=tag)
    for n in get_character_item("bot_info", "nickname"):
        jieba.add_word(n, tag=tag)

    # 支持中英文引号
    new_text = re.sub(r'[“"]([^”"]+)[”"]', repl, text)
    return new_text, mapping


class FormatDict(dict):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def __missing__(self, key):
        return '{' + key + '}'

class SQLInjectionDetector:
    """
    一个简化版的 SQL 注入检测器
    """
    # 常见的 SQL 注入关键字 / 操作符
    SQL_PATTERNS = [
        r"(?i)['|\"]\s+\bunion\b\s+\bselect\b",   # UNION SELECT
        r"(?i)['|\"]\s+\bor\b\s+1\s*=\s*1",       # OR 1=1
        r"(?i)['|\"]\s+\bor\b\s+'1'\s*=\s*'1",       # OR 1=1
        r"(?i)['|\"]\s+\band\b\s+1\s*=\s*1",      # AND 1=1
        r"(?i)['|\"]\s+\band\b\s+'1'\s*=\s*'1",      # AND 1=1
        r"(?i)['|\"]\s+\bdrop\b\s+\btable\b",     # DROP TABLE
        r"(?i)['|\"]\s+\binsert\b\s+\binto\b",    # INSERT INTO
        r"(?i)['|\"]\s+\bupdate\b\s+\b.*\bset\b", # UPDATE ... SET
        r"(?i)['|\"]\s+\bdelete\b\s+\bfrom\b",    # DELETE FROM
        r"(?i)['|\"]\s+\bsleep\s*\(",             # SLEEP()
        r"(?i)['|\"]\s+@@",                       # @@version, @@user 等
        r"(?i)['|\"]\s+\bxp_cmdshell\b",          # SQL Server 特有
        r"(?i)['|\"]\s+\bexec\b\s+\b",            # EXEC 调用
    ]

    def is_suspect(self, value: str) -> bool:
        """检测单个输入值是否疑似 SQL 注入"""
        if not isinstance(value, str):
            return False

        for pattern in self.SQL_PATTERNS:
            if re.search(pattern, value):
                return True
        return False

    def scan_params(self, param_input: str) -> dict:
        """
        检查参数字典 {param: value} 是否包含注入
        """
        status = False
        if self.is_suspect(param_input):
            status = True

        return status

def is_danger_sql(text):
    detector = SQLInjectionDetector()
    return detector.scan_params(text)

def difflib_similar(a: str, b: str, get_pinyin=True, ignore_case=False) -> float:
    """使用 difflib 判断字符串相似度

    Args:
        a (str): 字符串 a
        b (str): 字符串 b

    Returns:
        float: 相似度比例
    """
    if get_pinyin:
        a = ''.join(lazy_pinyin(a))
        b = ''.join(lazy_pinyin(b))
    if ignore_case:
        a = a.lower()
        b = b.lower()
    return SequenceMatcher(None, a, b).ratio()

def fuzzy_search(text, contents, ratio=0.65):
    """模糊搜索一个内容

    Args:
        text (str): 搜索文本
        contents (list[str]): 文本列表

    Returns:
        str: 搜索到的文本（来自文本列表）
    """
    return x[-1][0] if (x:=most_similarity_str_diff(text, [c for c in contents], ratio)) else None

def regex_search(r: str, search_list: list[str], **_) -> list[str]:
    """正则表达式搜索

    Args:
        r (str): 正则表达式
        search_list (list[str]): 待搜索列表

    Returns:
        list[str]: 匹配字符串列表
    """
    pattern = re.compile(r)

    return [
        item
        for item in search_list
        if pattern.search(item)
    ]


def regex_filter_text(r: str, search: str, **_) -> list[str]:
    """正则表达式过滤

    Args:
        r (str): 表达式
        search (str): 待过滤文本

    Returns:
        list[str]: 结果字符串列表
    """
    return re.split(r, search)

def regex_filter(r: str, search_list: list[str], **_) -> list[str]:
    """正则表达式列表过滤

    Args:
        r (str): 表达式
        search_list (list[str]): 待过滤列表

    Returns:
        list[str]: 结果字符串列表
    """
    pattern = re.compile(r)

    return [
        item
        for item in search_list
        if pattern.fullmatch(item)
    ]

def find_symmetric_around(s: str, center: str) -> tuple[str, str]:
    if center not in s:
        return "", 0
    idx = s.find(center)
    max_len = min(idx, len(s) - idx - 1)
    # print(max_len)
    result_list = []
    for i in range(max_len, 0, -1):
        left = s[idx - i:idx]
        right = s[idx + 1:idx + 1 + i]
        if left == right:
            result_list.append(left)
    # print(result_list)
    if result_list:
        result = max(result_list, key=len)
        return result, idx
    re_detect, new_index = find_symmetric_around(s[idx + 1:], center)
    # print(re_detect)
    if not re_detect:
        return "", 0
    return re_detect, new_index + idx + 1

def base64_encode(text):
    """将文本使用 base64 进行编码

    Args:
        text (str): 文本内容

    Returns:
        str: 编码文本
    """
    text_bytes = text.encode('utf-8')
    base64_encoded = base64.b64encode(text_bytes)
    base64_string = base64_encoded.decode('utf-8')
    return base64_string

def contains_blacklisted(expr: str) -> bool:
    blacklist = ['__', 'import', 'eval', 'exec', 'os', 'system', 'subprocess', 'open', 'attr', '\\']
    blacklist_whitelist = ['cos']
    check_expr = expr
    for allowed in blacklist_whitelist:
        check_expr = check_expr.replace(allowed, ' ')
    return any(bad in check_expr for bad in blacklist)

def is_repeated_substring(s: str, sub: str) -> bool:
    """是否有重复的子串 sub

    Args:
        s (str): 输入字符串
        sub (str): 需要查找的子串

    Returns:
        bool: 是否为子串组成
    """
    if not sub or not s:
        return False
    return s.replace(sub, "") == ""

def limit_str_len(s: str, max_len: int):
    """限制字符串长度

    Args:
        s (str): 字符串
        max_len (int): 最大长度

    Returns:
        str: 限制后的字符串
    """
    if len(s) > max_len:
        s = s[:max_len] + "..."
    return s

def valid_var_name(name: str):
    """验证变量名是否符合规范

    Args:
        name (str): 变量名

    Returns:
        bool: 结果
    """
    pattern = r"^[a-zA-Z_][a-zA-Z0-9_]*$"
    return bool(re.match(pattern, name))

def remove_prefix(text: str, prefix: tuple | str) -> str:
    """判断字符串前缀并去除前缀

    Args:
        text (str): 目标字符串
        prefix (tuple | str): 前缀字符串

    Returns:
        str: 结果
    """
    if isinstance(prefix, str):
        prefix = (prefix,)
    prefix = tuple(sorted(prefix, key=len, reverse=True))
    for p in prefix:
        if text.startswith(p):
            return text[len(p):]
    return text

def remove_suffix(text: str, suffix: tuple | str) -> str:
    """判断字符串后缀并去除前缀

    Args:
        text (str): 目标字符串
        prefix (tuple | str): 后缀字符串

    Returns:
        str: 结果
    """
    if isinstance(suffix, str):
        suffix = (suffix,)
    suffix = tuple(sorted(suffix, key=len, reverse=True))
    for p in suffix:
        if text.endswith(p):
            return text[:-len(p)]
    return text

def is_chinese(c) -> bool:
    pattern = r'[^\x00-\xff]'
    if re.match(pattern=pattern, string=c):
        return True
    return False

def get_msg_len(texts: Message) -> int:
    """获取用于 qq 消息的长度，字母算 1， 中文算 2，会计算空行占用

    Args:
        text (str): qq 消息文本

    Returns:
        int: 消息总长度
    """
    def get_text_len(text):
        format_text = text.strip().replace("\r", "\n")
        total_line_count = 0
        texts = text.split("\n")
        if len(texts) <= 1:
            return calc_len(format_text)
        for t in texts[:-1]:
            total_line_count += 36 - calc_len(t) % 36
        return total_line_count + calc_len(format_text.replace("\n", ""))
    total = 0
    for t in texts.extract_plain_text():
        total += get_text_len(t)
    return total

# 中文占比
def chinese_proportion(input_str) -> float:
    tfs = []
    for c in input_str:
        tfs.append(is_chinese(c))

    true_count = sum(tfs)
    total_count = len(tfs)
    if total_count < 1:
        return 0
    true_ratio = true_count / total_count
    return true_ratio

def calc_spacing(texts: list[str], target: str, padding: int=0) -> int:
    return calc_len(max(texts, key=lambda x: calc_len(x))) - calc_len(target) + padding

def calc_len(text):
    length = 0
    for char in text:
        # 如果是中文字符，加2
        if is_chinese(char):
            length += 2
        else:
            length += 1
    return length


def get_at_id(at_str) -> int:
    return int(at_str.split("[CQ:at,qq=")[-1].split("]")[0].split(",")[0])

def get_image_str(raw_message):
    """提取 qq 原消息中的图片

    Args:
        raw_message (str): 原本的消息

    Returns:
        tuple[str, tuple]: 返回待格式化消息和图片元组
    """
    images = [item.split(",")[0] for item in raw_message.split('[CQ:image,file=')[1:]]
    raw_message = re.sub(r'\[CQ:image,.*?\]', '{}', raw_message)
    raw_message = re.sub(r'\[CQ:.*?\]', '', raw_message)
    return (raw_message, tuple(images))

def to_spec_string(s, replace_to_horzline=False):
    """返回只包含中文 英文 数字 下划线 横线的字符串

    Args:
        s (str): 需要检测的字符串
        replace_to_horzline (bool, optional): 是否将非法字符替换成横线 否则是下划线. Defaults to False.

    Returns:
        str: 合法字符串
    """
    # 使用正则表达式替换不符合的字符（保留换行符）
    return re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9_\n-]', '_' if not replace_to_horzline else '-', s).replace("\n", "")
# print(chinese_proportion("你这个 situation 我觉得很 weird"))

def hash_text(text):
    """使用 SHA-256 将字符串转为 16 进制 HASH

    Args:
        text (str): 输入的字符串

    Returns:
        str: 输出的字符串
    """
    hash_object = hashlib.sha256(text.encode('utf-8'))
    hex_result = hash_object.hexdigest()
    return hex_result.upper()


def hash_byte(byte):
    """使用 SHA-256 将字节码转为 16 进制 HASH

    Args:
        byte (Any): 输入

    Returns:
        str: 输出的字符串
    """
    # 使用 SHA-256 哈希算法
    hash_object = hashlib.sha256(byte)
    # 将哈希值转换为十六进制字符串
    hex_result = hash_object.hexdigest()
    return hex_result.upper()

def fullwidth_to_halfwidth(text):
    """将字符串中的全角字符替换为半角字符。（注意：中文标点【】之类的不算可替换的全角字符）

    Args:
        text (str): 输入字符串

    Returns:
        str: 返回的内容
    """
    result = []
    for char in text:
        code_point = ord(char)
        if 65281 <= code_point <= 65374:
            result.append(chr(code_point - 0xFEE0))
        elif code_point == 12288:
            result.append(chr(32))
        else:
            result.append(char)
    return ''.join(result)

def replace_chinese_punctuation(text: str) -> str:
    """替换中文标点到英文

    Args:
        text (str): 需要替换的字符串

    Returns:
        str: 替换好的字符串
    """
    punctuation_map = {
        "，": ",",
        "。": ".",
        "！": "!",
        "？": "?",
        "：": ":",
        "；": ";",
        "“": "\"",
        "＃": "#",
        "”": "\"",
        "‘": "'",
        "’": "'",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
        "《": "<",
        "》": ">",
        "、": ",",
        "＝": "=",
        "｜": "|",
        "～": "~",
        "—": "-",
        "…": "...",
        "＾": "^",
        "＊": "*",
        "－": "-"
    }
    for chinese_punc, english_punc in punctuation_map.items():
        text = re.sub(re.escape(chinese_punc), english_punc, text)
    return text

def me_to_you(content: str, keep_quote_content: bool = False) -> str:
    pattern = r'[“"]([^”"]+)[”"]'
    def swap(text: str) -> str:
        return (
            text.replace("我", "__TMP__")
                .replace("你", "我")
                .replace("__TMP__", "你")
        )

    result = []
    last_end = 0
    for match in re.finditer(pattern, content):
        start, end = match.span()

        normal_part = content[last_end:start]
        result.append(swap(normal_part))

        quoted_text = match.group(0)

        if keep_quote_content:
            result.append(quoted_text)
        else:
            # 仅替换引号内部内容。
            inner = quoted_text[1:-1]
            result.append(quoted_text[0] + swap(inner) + quoted_text[-1])

        last_end = end
    tail = content[last_end:]
    result.append(swap(tail))

    return ''.join(result)

def doubt_to_excl(content):
    content = replace_chinese_punctuation(content)
    return content.replace("嘛?", "!").replace("吗", "").replace("?", "!")

def merge_positive_negative(content):
    result_is = content.replace("不不", "是")
    result_is = re.sub(r"(.*?)是是", lambda match: prefix + "是是" if (prefix:=match.group(1)) else prefix + "是", result_is)
    return result_is

def html_text(text):
    return text.replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace('"', "&quot;")

def try_split_left_right_equals(text, splits, total_split_return=False):
    """以 ABA 的格式分隔字符

    Args:
        text (str): 输入的文本
        splits (str): 分割字符B
        total_split_return (bool): 是否返回完整的被分割字符

    Returns:
        tuple(list, str): 分割完的字符，第一项为前后缀，第二项为被分割的字符
    """
    result = []
    split_return = []
    for s in splits:
        pattern = rf"(.*?(.){s}\2)(.*)"
        pt2 = rf".*((.){s}\2)"
        match_split = re.match(pt2, text)
        match = re.match(pattern, text)
        if match is None:
            continue
        prefix = match.groups()[0]
        split_return = s
        if total_split_return:
            split_return = match_split.groups()[0]
        result = list((prefix.split(match_split.groups()[0])[0], match.groups()[-1]))
        break
    return (result, split_return)

def replace_all(*replace_strings: tuple[str, str] | tuple[str], text):
    result = text
    try:
        for o, n in replace_strings:
            result = result.replace(o, n)
    except ValueError:
        for o in replace_strings:
            result = result.replace(o, "")
    return result

def remove_punctuation(text: str) -> str:
    """移除标点

    Args:
        text (str): 输入的文本

    Returns:
        str: 移除标点的文本
    """
    text = replace_chinese_punctuation(text)
    return text.translate(str.maketrans('', '', string.punctuation))


def jaccard_similarity(str1: str, str2: str, get_pinyin=True, ignore_case=False) -> float:
    """计算字符串集合的交集与并集的比例相似度（中文会被转换为拼音）

    Args:
        str1 (str): 第一个字符串
        str2 (str): 第二个字符串

    Returns:
        float: 相似度(0~1)
    """
    if get_pinyin:
        str1 = ''.join(lazy_pinyin(str1))
        str2 = ''.join(lazy_pinyin(str2))
    # str1 = ''.join(lazy_pinyin(str1))
    # str2 = ''.join(lazy_pinyin(str2))
    set1 = set(str1)
    set2 = set(str2)
    intersection = len(set1.intersection(set2))
    union = len(set1.union(set2))
    return intersection / union

def text_combinations(text: tuple[str] | str, **kwargs: tuple[str] | str):
    """字符串排列组合

    Args:
        text (tuple[str] | str): 主要字符串 （需要可被 format）
        **kwargs (tuple[str] | str): format 字符串

    Returns:
        list: 获得的排列组合
    """
    result_strs = []
    items = []
    for k, v in kwargs.items():
        if isinstance(v, str):
            v = v,
        items.append((k, v))
    results = list(itertools.product(*tuple([i[1] for i in items])))
    for result in results:
        result_dict = {}
        for i in range(len(kwargs)):
           result_dict[items[i][0]] = result[i]
        if isinstance(text, str):
            result_strs.append(text.format(**result_dict))
            continue
        for t in text:
            result_strs.append(t.format(**result_dict))
    return list(set(result_strs))

def most_similarity_str(input_str: str, str_list: list[str], threshold: float=0) -> list[tuple[str, int]]:
    similarities = []
    for s in str_list:
        similarities.append((s, jaccard_similarity(input_str, s)))
    return [x for x in sorted(similarities,key=lambda x: x[1]) if x[1] > threshold]

def most_similarity_str_diff(input_str: str, str_list: list[str], threshold: float=0) -> list[tuple[str, int]]:
    similarities = []
    for s in str_list:
        similarities.append((s, difflib_similar(input_str, s, ignore_case=True)))
    return [x for x in sorted(similarities,key=lambda x: x[1]) if x[1] > threshold]



def remove_invisible(text: str):
    return "".join(
        ch for ch in text
        if unicodedata.category(ch)[0] != "C" or ch in ("\n", "\r")
    )
