"""网络统计的数据结构：分钟桶与窗口汇总。"""
from dataclasses import dataclass, field, fields


@dataclass
class NetBucket:
    """一分钟内的网络指标聚合。"""
    sys_rx: int = 0
    sys_tx: int = 0
    peak_rx: float = 0.0
    peak_tx: float = 0.0
    api_count: int = 0
    api_fail: int = 0
    api_lat_sum: float = 0.0
    api_lat_max: float = 0.0
    api_out: int = 0
    api_in: int = 0
    http_count: int = 0
    http_fail: int = 0
    http_lat_sum: float = 0.0
    http_lat_max: float = 0.0
    http_down: int = 0
    http_up: int = 0
    actions: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "NetBucket":
        """从落盘 JSON 恢复桶，忽略未知字段；actions 缺失/非法时按空表处理。"""
        valid = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in data.items() if k in valid}
        raw_actions = kwargs.get("actions") or {}
        kwargs["actions"] = {
            str(k): int(v) for k, v in raw_actions.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        return cls(**kwargs)


@dataclass
class NetSummary:
    """一段时间窗口内的网络指标汇总。"""
    sys_rx: int = 0
    sys_tx: int = 0
    peak_rx: float = 0.0
    peak_rx_at: float | None = None
    peak_tx: float = 0.0
    peak_tx_at: float | None = None
    api_count: int = 0
    api_fail: int = 0
    api_lat_sum: float = 0.0
    api_lat_max: float = 0.0
    api_out: int = 0
    api_in: int = 0
    http_count: int = 0
    http_fail: int = 0
    http_lat_sum: float = 0.0
    http_lat_max: float = 0.0
    http_down: int = 0
    http_up: int = 0
    busiest_hour_at: float | None = None
    busiest_hour_rx: int = 0
    busiest_hour_tx: int = 0
    busiest_hour_api: int = 0
    api_busiest_hour_at: float | None = None
    api_busiest_hour_count: int = 0
    api_busiest_hour_actions: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class NetPoint:
    """图表用的一个时间桶：整机收发字节与 OneBot API 次数/耗时。"""
    at: float
    rx: int = 0
    tx: int = 0
    api_count: int = 0
    api_lat_sum: float = 0.0
    api_lat_max: float = 0.0
    api_fail: int = 0
