__plugin_name__ = "ai_helper"

INPUT_MAX_LENGTH = 10000

# /ai 指令的别名（agent 内识别同聊天追加消息是否为 ai 指令时复用）
COMMAND_ALIAS = ["ai"]

# MAX_CHECK_TIMES = 1400
MAX_TOOL_CALL_TIMES = 7000

# 单轮熔断：对话时长墙钟与累计 credits 消耗的硬上限。run_agent 在每次发起模型
# 调用前检查，超限即中断收尾并结算（防失控对话无限消耗，见 agent._check_turn_budget）
TURN_TIME_LIMIT = 5 * 3600              # 单轮最长 5 小时
TURN_CREDITS_LIMIT = 24_000_000         # 单轮最多消耗 2400 万 credits
# /ai -c history 展示：转发单节点截断长度与整包失败后分块转发的每块节点数
HISTORY_NODE_MAX_CHARS = 3000
HISTORY_FORWARD_GROUP_NODES = 25
# AI 免费 credits 额度（每自然周，周一 00:00 GMT+8 重置；超出部分从自存 credits 扣）
TOKENS_LIMIT_WEEKLY = 12_000_000

# 长上下文：历史条数不设上限（长期保留），历史估算占用达模型上下文预算
# （context_limit）的该比例时，把最旧部分压缩成摘要
COMPRESS_TRIGGER_RATIO = 0.68
# 字符 → token 估算系数（中文约 1 token / 1.5~2 字，取偏小值防低估占用）
CONTEXT_TOKEN_CHARS = 1.6
# 压缩时保留的最新的记录条数（其余压缩进摘要）
CONTEXT_KEEP_RECENT = 20
# 摘要最大长度（传给 ai_configs 里 memory 提示词的 {max_length}）
COMPRESS_MAX_LENGTH = 20000

# 思路笔记：轮末把本轮 reasoning 提炼成短笔记随条目入历史、下轮注入上下文
# 想要彻底关闭：把 THINKING_NOTE_ENABLED 设为 False（不做提炼调用，历史条目不带 thinking 字段）
THINKING_NOTE_ENABLED = False
THINKING_NOTE_MAX_LENGTH = 150        # 笔记字数上限（传给 ai_configs 里 thinking 提示词）
THINKING_NOTE_INPUT_CHARS = 8000      # 参与提炼的 reasoning 输入上限（超长取尾部）

# ask_user 相关性判定：用户回复后用 oneshot 能力模型（LLM_CAPABILITIES.oneshot）
# oneshot 判断「这条回复是否在回答 AI 的问题」，置信度低于阈值时要求用户确认
# （1=确认是回复；2=拒绝并结束提问；其他消息作为新回复重新判定）。
# 判定调用失败时跳过判定（直接采纳回复，不阻塞提问）
ASK_RELEVANCE_CONFIDENCE = 60

# 单会话 history 文件夹（AI 转存文件）的资源上限
HISTORY_MAX_FILES = 256                 # 最多 256 个文件
HISTORY_MAX_SIZE = 10 * 1024 * 1024     # 最多 10 MB

# 每个用户最多可创建的 AI 会话数（含默认会话）
MAX_SESSIONS = 40
# 会话最长名字
SESSION_NAME_MAX_LEN = 20

# ---- 共享会话（多用户共享一个 AI 会话，见 share.py）----

# 共享会话的存储目录与文件名（ai_historys 下单开，与用户目录平级）
SHARED_DIR_NAME = "shared"              # data/ai_historys/shared/<群号码>/
SHARED_META_FILE = "meta.json"          # 状态文件（群主/成员/请求/屏蔽等）
SHARED_HISTORY_FILE = "history.json"    # 共享历史（与普通会话同格式）
SHARED_GLOBAL_META_FILE = ".global_meta.json"  # 共享全局状态（群号码水位 next_code_n，只增不减，可扩展）

# 用户目录下的状态文件（. 开头，AISession.all 扫描天然跳过）
JOINED_FILE = ".joined"                 # 已加入的共享会话群号码，每行一个，顺序即 a 序号
CURRENT_SHARED_FILE = ".current_shared" # 旧版双指针遗留（仅用于迁移到统一指针，迁移后即删）

# 群号码：AI0000 起递增，数字最少 4 位（≥10000 自然变 5 位），最多 8 位
SHARED_CODE_PREFIX = "AI"
SHARED_CODE_WIDTH = 4
SHARED_CODE_MAX_N = 99_999_999

# 限额
MAX_SHARED_MEMBERS = 10                 # 单个共享会话成员上限（群主是 1 号成员，占名额）
MAX_JOINED_SHARED = 20                  # 单用户最多同时加入（含创建）的共享会话数
JOIN_REQUEST_COOLDOWN = 600             # 重复请求加入的冷却秒数（10 分钟）

# /ai -c rev 支持的操作
SHARED_REQUEST_OPS = ("apr", "rej", "block")
# 新建共享会话的默认标题
DEFAULT_SHARED_TITLE = "共享会话"
# /ai -c history 最多展示的普通记录条数（每条拆 提问+回答 两个转发节点）
MAX_HISTORY_VIEW = 30

# 生成图片 credits 用量
# hd 按账单实际价格校准）
IMAGE_GEN_CREDITS_NORMAL = 176000
IMAGE_GEN_CREDITS_HD = 480000
# 参考图数量上限（Seedream 多图融合上限 10 张；ref 与 url 两入口合计）
IMAGE_GEN_MAX_REF_IMAGES = 10

# 插入消息的图片大小上限（insert_image / gen_image 共用；url 下载与本地文件同一上限）
MAX_INSERT_IMAGE_SIZE = 10 * 1024 * 1024

# url 下载文件最大大小（下载走流式落盘，不整文件进内存）
MAX_DOWNLOAD_FILE_SIZE = 200 * 1024 * 1024
# 下载总超时（秒）：200MiB 大文件需要更长的传输时间
DOWNLOAD_TIMEOUT = 300
# 超过该大小的文本下载不做 utf-8 转码（避免整文件解码进内存；大文本多为 utf-8 本身）
MAX_DOWNLOAD_TEXT_CONVERT_SIZE = 20 * 1024 * 1024

# temp 单文件上限 / 单用户单轮总量上限
# （temp 每轮对话开始与结束都会清空，总量上限是防单轮内累积过量；超限写盘方报错）
MAX_TEMP_FILE_SIZE = 200 * 1024 * 1024
MAX_TEMP_TOTAL_SIZE = 800 * 1024 * 1024

# zip_files 打包的压缩包大小上限
MAX_ZIP_SIZE = 50 * 1024 * 1024

# extract_archive 解压上限（防压缩炸弹：条目数 / 解压总大小）
MAX_EXTRACT_FILES = 200
MAX_EXTRACT_TOTAL_SIZE = 100 * 1024 * 1024

# 语法检测的文件/内联代码大小上限（防超大输入拖垮解析进程）
MAX_SYNTAX_CHECK_SIZE = 1 * 1024 * 1024

# content_search 的全文匹配超时（秒）：匹配在子线程执行，超时即报错返回；
# 灾难性回溯正则最多占住一个后台线程，不再冻结事件循环。
# 线程无法强杀，超时的匹配线程会跑完才释放，因此文件大小另设上限，
# 压缩"超时后线程长跑"的最坏情况
CONTENT_SEARCH_TIMEOUT = 5
CONTENT_SEARCH_MAX_SIZE = 2 * 1024 * 1024   # 全文匹配的文件大小上限（2 MiB）

# 语法检测子进程超时（秒），超时 kill
SYNTAX_CHECK_TIMEOUT = 15

# 语法检测子进程的地址空间上限（字节）：python/json 解析器用默认档；
# node（V8 启动即预留 ~1GiB 虚拟内存，512MiB 下 node 20 直接 OOM）必须单独放宽
SYNTAX_CHECK_AS_LIMIT = 512 * 1024 * 1024
SYNTAX_CHECK_AS_LIMIT_NODE = 2 * 1024 * 1024 * 1024

# ---- run_python 工具（沙箱内对文件副本执行 AI 编写的分析代码，见 functions/codeexec.py）----

RUN_PYTHON_TIMEOUT = 30                  # 沙箱墙钟超时（秒）
RUN_PYTHON_MEM_MB = 768                  # 内存上限（MB），matplotlib + numpy 同 calc 绘图档
RUN_PYTHON_FSIZE_MB = 16                 # 工作区内单文件写入上限（MB），要保存图表
RUN_PYTHON_OUTPUT_LIMIT = 8000           # 捕获 print 输出的最大字符数（超出保留末尾）
RUN_PYTHON_MAX_CODE = 20000              # 代码字符数上限
RUN_PYTHON_MAX_INPUT_SIZE = 20 * 1024 * 1024   # 输入文件大小上限
RUN_PYTHON_MAX_FILES = 10                # 产出文件数量上限
RUN_PYTHON_MAX_FILE_SIZE = 10 * 1024 * 1024    # 产出单文件大小上限

# 视觉模型名（图片直注入的判据 + 全插件单点引用，禁止再硬编码）
FLASH_MODEL = "deepseek-flash"

# ---- 多 Provider：模型目录 / 能力配置 / 流式日志（配置单点，可在此直接改）----
# 说明：密钥与端点写在 keys.py 的 LLM_PROVIDERS（keys.py 不提交）；
# 本段只放"可提交"的目录信息：别名 → provider/模型/能力/计费倍率/上下文上限。
# 切换第三方（如 DeepSeek）：在 keys.py 加 provider 配置，再在此处加一个别名即可。

# 默认模型别名（/ai 不带 -m 时使用）
LLM_DEFAULT_MODEL = "dsflash"

# 主对话的采样温度（各模型可在 LLM_MODELS 的目录项里用 "temperature" 覆盖——
# 部分模型对温度有限制，例如 Moonshot 的 kimi-k3 只接受 1，传别的值会 400）
LLM_DEFAULT_TEMPERATURE = 0.5

# 高级模型（受白名单限制）：写在这里的别名只有白名单用户（见 pro.py，
# 用户名单在 _botsettings.json 的 ai_pro_users）与 SUPERUSER 能选择使用
LLM_PRO_MODELS = ["kimipro", "grok"]

# 模型别名 → 目录项；provider 需在 keys.py 的 LLM_PROVIDERS 里存在。
# 可选字段 temperature：覆盖该模型的采样温度（缺省用 LLM_DEFAULT_TEMPERATURE）
LLM_MODELS = {
    "flash": {
        "provider": "glm",
        "model": "glm-5.3-flash",
        "vision": True,              # 是否支持图片/视觉输入（决定图片直注入与带图切换）
        "video": True,               # 是否接受 video_url 段（决定视频直注入与带视频切换）
        "context_limit": 1_000_000,  # 输入上下文上限（tokens，触发轮内折叠）
        "credit_multiplier": 1,      # credits 计费倍率
        "cache_credit_ratio": 0.25,  # 缓存命中的 tokens 按该比例计费（GLM 口径）
        "description": "GLM-5.3 flash 模型",
    },
    "pro": {
        "provider": "glm",
        "model": "glm-5.3",
        "vision": False,
        "video": False,
        "context_limit": 1_000_000,
        "credit_multiplier": 10,
        "cache_credit_ratio": 0.25,
        "description": "GLM-5.3 模型",
    },
    "dsflash": {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "vision": True,
        "video": False,
        "context_limit": 1_000_000,
        "credit_multiplier": 1.2,
        "cache_credit_ratio": 0.02,
        "description": "Deepseek V4.1 flash 模型",
    },
    "kimipro": {
        "provider": "moonshot",
        "model": "kimi-k3",
        "temperature": 1,          # kimi-k3 只接受 temperature=1
        "vision": True,
        "video": False,
        "context_limit": 1_048_576,
        "credit_multiplier": 40,
        "cache_credit_ratio": 0.1,
        "description": "KIMI K3 模型",
    },
    "grok": {
        "provider": "xai",
        "vision": True,
        "model": "grok-4.6",
        "video": False,
        "context_limit": 500_000,
        "credit_multiplier": 20,
        "cache_credit_ratio": 0.25,
        "description": "Grok 4.6 模型",
    },
    "minimax": {
        "provider": "minimax",
        "vision": True,
        "model": "MiniMax-M3",
        "video": False,
        "context_limit": 1_000_000,
        "credit_multiplier": 2.5,
        "cache_credit_ratio": 0.2,
        "description": "MiniMax M3 模型",
    },
    "qwenflash": {
        "provider": "qwen",
        "vision": True,
        "video": True,
        "model": "qwen3.8-flash",
        "context_limit": 1_000_000,
        "credit_multiplier": 1.15,
        "cache_credit_ratio": 0.125,
        "description": "Qwen 3.8 Flash 模型",
    }
    # "xzadudu179": {
    #     "provider": "kirari",
    #     "model": "xzadudu179",
    #     "vision": True,
    #     "context_limit": 1_000_000,
    #     "credit_multiplier": 0,
    #     "description": "???",
    # },
    # "localgpt": {
    #     "provider": "local",
    #     "model": "gpt-oss-20b",
    #     "vision": False,
    #     "context_limit": 32000,
    #     "credit_multiplier": 0,
    #     "description": "本地 gpt 小模型，只有32k上下文，没什么用但免费",
    # }


}

# 能力配置：各项能力用哪个 provider/模型；api 标识实现方式
# （"chat" 走对话协议；"openai_images" 走 OpenAI 兼容 /images/generations；
#   glm_* 为 GLM 专属接口；不方便的第三方可保留 glm 实现）
LLM_CAPABILITIES = {
    "vision": {"provider": "qwen", "model": "qwen3.8-flash", "api": "chat"},
    # 视频单独一项能力：video_url 段只有 GLM 端点接受（DeepSeek 等 OpenAI 兼容端点
    # 会在 JSON 层直接拒绝该段，实测 http 422 unknown variant 'video_url'）
    "video": {"provider": "qwen", "model": "qwen3.8-flash", "api": "chat"},
    "ocr": {"provider": "glm", "model": "glm-ocr", "api": "glm_layout_parsing"},
    # 图片生成：OpenAI 兼容 images 抽象层，当前接火山方舟 Seedream（质量档位=选模型：
    # Seedream 没有 quality 字段）。模型 ID 以方舟控制台为准，直接改这里即可换版本/供应商；
    # gpt-image 这类"单模型 + quality 字段"的供应商再加 quality_map（如 {"normal": "medium"}）
    "image_gen": {
        "provider": "doubao",
        "api": "openai_images",
        "input": ["text", "image"],   # 声明支持的输入模态；不支持 image 时 gen_image 显式报错
        "models": {
            "normal": "doubao-seedream-5-0-lite-260128",
            "hd": "doubao-seedream-5-0-pro-260628",
        },
        "extra_body": {"watermark": False},
    },
    "web_reader": {"provider": "glm", "model": "", "api": "glm_reader"},
    "moderation": {"provider": "glm", "model": "", "api": "glm_moderations"},
}

# 视频限时链接的有效期（秒）：模型服务端要拉取数 MB 视频，默认 30s 太紧，
# 抓取超时就会变成 1210「媒体加载失败」→ 模型看不到视频
VIDEO_URL_TTL = 300

# 半流式日志：把模型的增量输出（思考/回复/工具调用）逐块写进 ai_helper 调试日志，
# 便于后台排查模型输出问题；最终回复形态与计费完全不受影响
LLM_STREAM_LOG = True

# 单次对话调用超时（秒）
LLM_TIMEOUT = 1200.0

# 缓存 tokens 的默认计费倍率（未在模型目录里单独配置时使用；0.25 = GLM 口径）
DEFAULT_CACHE_CREDIT_RATIO = 0.25

# ---- 动态模型分配（按话题自动挑选默认模型）----
# 仅在"用户没有自己设置默认模型（/ai -m xxx）且本次没带 -m"时生效；
# 想要彻底关闭：把 LLM_TOPIC_ROUTING_ENABLED 设为 False（行为与关闭前完全一致）
# 保留字：/ai -m auto 表示"按话题自动选择模型"（可存为默认模型，也可临时使用）
LLM_AUTO_MODEL_ALIAS = "auto"

LLM_TOPIC_ROUTING_ENABLED = True

# ---- MCP 服务器接入（配置见 keys.py 的 MCP_SERVERS）----
# 想要彻底关闭：把 MCP_ENABLED 设为 False（不发起任何 MCP 请求/子进程，行为与关闭前完全一致）
MCP_ENABLED = True
MCP_TIMEOUT = 15              # 单次 MCP 请求超时（秒）
MCP_STDIO_BOOT_TIMEOUT = 30   # stdio server 启动 + 握手超时（秒）
MCP_RESULT_MAX_CHARS = 200_000  # 工具结果字符上限（超出截断；>1 万仍走通用压缩转文件）

# 类别 → 模型别名（键就是分类器要输出的类别，单点维护：改这里即可增删类别/换模型）
LLM_TOPIC_ROUTING = {
    "闲聊": "qwenflash",
    "创作故事": "qwenflash",
    "世界知识": "dsflash",
    "撰写故事": "pro",
    "角色扮演": "flash",
    "其他编程": "dsflash",
    "其他前端任务": "dsflash",
    "前端简单任务": "dsflash",
    "前端中型任务": "dsflash",
    "前端复杂任务": "dsflash",
    "前端视觉还原": "dsflash",
    "单点BUG修复": "dsflash",
    "堆栈报错/深层逻辑报错查看": "dsflash",
    "信息检索": "dsflash",
    "其他": "dsflash",
}

# 分类器候选链（按顺序尝试，前一个失败就换下一个）：直接给 provider + model，
# 无需进 LLM_MODELS 目录。实测（2026-09）：glm-4.7-flash 限流严重（账户级 rate_limit），
# glm-4.7-flashx 单次 40s 太慢，glm-4.5-air 约 1s、glm-4-flashx 约 0.2s 稳定可用，
# 故把稳定的放前面、免费的放最后兜底。
LLM_TOPIC_CLASSIFIERS = [
    {"provider": "glm", "model": "glm-4-flashx"},
    {"provider": "glm", "model": "glm-4.5-air"},
    {"provider": "glm", "model": "glm-4.7-flash"},
]
LLM_FREE_MODELS = [
    {"provider": "glm", "model": "glm-4-flashx"},
    {"provider": "glm", "model": "glm-4.5-air"},
]
LLM_TOPIC_BILLABLE = False   # 分类调用是否计入用户 credits（内部开销，默认不计）
LLM_TOPIC_MAX_CHARS = 500    # 本次输入最多取前 N 字
# 话题判断要带上下文：角色扮演/设定常出现在对话开头，只看当前这句会判错
LLM_TOPIC_CONTEXT_ITEMS = 3   # 取最近 N 轮历史（用户+AI）
LLM_TOPIC_CONTEXT_CHARS = 600  # 上下文总长度上限（超出截断，控制 tokens 与延迟）
LLM_TOPIC_TIMEOUT = 12.0      # 单个候选模型的超时；超时/失败换下一个，全失败用兜底类别
LLM_TOPIC_FAIL_STREAK = 3    # 整条候选链都失败达该次数 → 熔断
LLM_TOPIC_COOLDOWN = 20.0   # 熔断时长（秒）；期间不发起分类请求，直接用兜底类别

# 共享会话插入模式：待插入消息队列上限（对话进行中其他成员的消息）
MAX_PENDING_INSERTS = 5

# GLM thinking 参数（交错式思考）：
# 交错式思考自 GLM-4.5 起默认支持（工具调用之间/收到工具结果后继续思考），
# 硬性要求是把 assistant 消息的 reasoning_content 原样随工具结果回传（run_agent 已实现）。
# "clear_thinking": False 会额外开启保留式思考（跨轮保留思考内容，token 消耗显著更高）
THINKING_PARAMS = {
    "type": "enabled",
    # "clear_thinking": False,
}

# ---- 轮内上下文折叠（长时运行 agent：单轮持续调工具导致 messages 膨胀时主动瘦身）----

# 模型 → 输入上下文上限（tokens），按当次调用的模型动态查找
MODEL_CONTEXT_LIMITS = {
    "glm-5.3": 1_000_000,
    "glm-5.3-flash": 1_000_000,
    "glm-5.3-flashx": 1_000_000,
}
CONTEXT_LIMIT_DEFAULT = 1_000_000        # 未知模型的兜底上限
FOLD_TRIGGER_RATIO = 0.75                # 真实输入达上限 75% → 一级折叠（删最早 reasoning）
FOLD_HARD_RATIO = 0.90                   # 达 90% → 二级折叠（早期工具结果替换为占位符）
FOLD_KEEP_RECENT_ASSISTANTS = 10         # 最近 N 条 assistant 保持原样（含完整思考）
FOLD_KEEP_RECENT_TOOLS = 10              # 最近 N 条 tool 消息保持原样

MAX_HISTORY_FILE_COUNTS = 256
MAX_HISTORY_FILES_SIZE = 155 * 1024 * 1024

# ---- 网络搜索（search/ 包：多引擎抽象 + 按序回退）----
# 引擎名单与顺序在 keys.SEARCH_PROVIDERS（dict 书写顺序即回退优先级，删项即禁用）
SEARCH_TIMEOUT = 15.0                 # 单引擎搜索超时（秒）
SEARCH_COOLDOWN_QUOTA = 6 * 3600.0    # 额度用完（tavily 432 / brave 月配额）：6h 后重试探路
SEARCH_COOLDOWN_AUTH = float("inf")   # key 无效：本进程内不再使用该引擎（重启才重试）
SEARCH_COOLDOWN_RETRYABLE = 60.0      # 限流/超时/网络抖动：短冷却后重试
SEARCH_COOLDOWN_UNKNOWN = 600.0       # 未分类错误：10 分钟冷却
# ddgs（duckduckgo 引擎）的后端名单，逗号分隔、按序尝试，只允许 ddgs 在 text 类
# 真实注册的名字：brave / duckduckgo / google / grokipedia / mojeek / startpage /
# wikipedia / yahoo（写错名字时 ddgs 会静默退回 "auto"，又会轮番去撞被墙的站点）。
# 默认取 2026-09 实测能返回结果的 yahoo + 廉价的 duckduckgo；可用
# keys.SEARCH_PROVIDERS 的 duckduckgo.backend 按部署环境覆盖
SEARCH_DDGS_BACKENDS = "yahoo,duckduckgo"

# ---- 用户私聊文件缓存（received_files.py：get_received_files 工具的数据源）----
RECEIVED_FILES_KEEP_PER_USER = 50     # 每个用户最多缓存的文件条数
RECEIVED_FILES_KEEP_TOTAL = 500       # 全局最多缓存的文件条数（防内存/磁盘膨胀）
RECEIVED_FILES_DEDUPE_WINDOW = 60.0   # 同文件双路上报（消息段+notice）的判重窗口（秒）

# 快照恢复时原模型不可用（高级模型无权限）：让用户重选模型的交互预算
RESUME_MODEL_ATTEMPTS = 3        # 最多询问次数
RESUME_MODEL_TIMEOUT = 60.0      # 总等待上限（秒），超时回落默认模型

# ---- 浏览器工具（browsertools.py：元素监听 / 页面录制）----
BROWSER_NAV_WAIT_MS = 2000            # 页面加载完成后的额外等待（渲染/动画起步）
MONITOR_MAX_DURATION = 60             # 元素监听的最长采样时长（秒）
MONITOR_MAX_INTERVAL = 30             # 元素监听的采样间隔上限（秒）
# screenshot_page 的等待预算（真实墙钟等待，不是虚拟时间）：
# wait_ms 是「wait_until 满足后」的缓冲等待上限；wait_until 是条件轮询上限；
# TOTAL_BUDGET 是单次截图的总预算，各阶段共享剩余预算，超出则跳过剩余阶段
SCREENSHOT_MAX_WAIT_MS = 30000        # 条件满足后的缓冲等待上限（毫秒）
SCREENSHOT_MAX_WAIT_UNTIL_MS = 60000  # wait_until 条件轮询的上限（毫秒）
SCREENSHOT_TOTAL_BUDGET = 75          # 单次截图总预算（秒，含启动/加载/等待/出图）
# 本地 HTML/SVG 渲染默认离线（SSRF 防护：内网/loopback/任意域一律进死代理），
# 仅此白名单内的公共包托管 CDN 走直连放行；页面重定向逐跳重新判定，内网依旧不可达
SCREENSHOT_FILE_CDN_BYPASS = ("*.unpkg.com", "cdn.jsdelivr.net", "cdnjs.cloudflare.com")

# view_image / screenshot_page 独立分析的 model="auto" 路由：
# prompt 命中审美/设计类关键词 → aesthetic 模型（GLM 视觉审美更强），
# 否则（内容识别/细节/世界知识类）→ detail 模型（qwenflash）；别名须在 LLM_MODELS
# 且具备 vision 能力，不具备时自动回退默认视觉模型
VISION_AUTO_AESTHETIC_KEYWORDS = (
    "审美", "好看", "美观", "漂亮", "丑", "配色", "色彩", "构图", "排版", "布局",
    "设计感", "视觉效果", "视觉风格", "颜值", "艺术", "好看吗", "好不好看",
)
VISION_AUTO_MODEL_ALIASES = {"aesthetic": "flash", "detail": "qwenflash"}
RECORD_MAX_DURATION = 60              # 页面录制的最长时长（秒）
RECORD_DEFAULT_RENDER_WIDTH = 1920    # 录制浏览器布局宽度的缺省值（所有档位统一，桌面排版）
RECORD_LAYOUT_MAX_WIDTH = 3840        # 布局宽度上限
# 录制质量档位：output_width 是输出视频宽度（由档位单点定义，工具不再单独收 width 参数）。
# 录制机制为 headless + GPU 渲染 + CDP 画面采集，再按时间戳重采样成恒定帧率编码。
# x264_params 的 aq-mode=3 加强自适应量化，抑制 yuv420p 渐变色带（颜色分层）。
RECORD_QUALITY_PRESETS = {
    "low": {"output_width": 640, "fps": 10, "crf": 32, "preset": "veryfast"},
    "medium": {"output_width": 1280, "fps": 15, "crf": 25, "preset": "veryfast"},
    "high": {"output_width": 1920, "fps": 30, "crf": 14, "preset": "faster",
             "x264_params": "aq-mode=3:aq-strength=1.0"},
    "max": {"output_width": 1920, "fps": 30, "crf": 8, "preset": "medium",
            "x264_params": "aq-mode=3:aq-strength=1.2"},
}