"""网络指标的存储与聚合：分钟桶累加、24 小时保留窗口、落盘与窗口汇总。"""
import json
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from nonebot.log import logger

from .buckets import NetBucket, NetPoint, NetSummary

DEFAULT_PATH = Path("data/net_stats.json")
# 保留最近 24 小时，一分钟一个桶（1440 个）
RETENTION_MINUTES = 24 * 60
# 整机计数器两次采样的最大间隔（秒）：超过视为进程被挂起/时钟跳变，不把
# 这段时间的流量硬塞进当前分钟，避免造出一个假峰值
MAX_SAMPLE_GAP = 180.0


class NetworkMonitor:
    """网络指标的内存聚合与落盘。"""

    def __init__(self, path: Path = DEFAULT_PATH):
        self.path = Path(path)
        self._buckets: dict[int, NetBucket] = {}
        self._loaded = False
        self._last_sample_time: float | None = None
        self._last_rx = 0
        self._last_tx = 0

    def load(self) -> None:
        """首次使用时加载历史桶；文件缺失/损坏都从空数据开始，不影响运行。"""
        if self._loaded:
            return
        self._loaded = True
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            raw_buckets = payload.get("buckets", {}) if isinstance(payload, dict) else {}
            for key, value in raw_buckets.items():
                if not isinstance(value, dict):
                    continue
                try:
                    self._buckets[int(key)] = NetBucket.from_dict(value)
                except Exception as ex:
                    logger.debug(f"跳过损坏的网络统计桶 {key!r}: {ex}")
        except FileNotFoundError:
            pass
        except Exception as ex:
            logger.warning(f"读取网络统计缓存失败，将从空数据开始: {ex}")
        self._prune()

    def _prune(self, now: float | None = None) -> None:
        """删除超过保留窗口的桶。"""
        current = int((time.time() if now is None else now) // 60)
        expired = [minute for minute in self._buckets if minute < current - RETENTION_MINUTES]
        for minute in expired:
            del self._buckets[minute]

    def _bucket(self, now: float | None = None) -> NetBucket:
        """取当前分钟桶，不存在则创建。"""
        self.load()
        timestamp = time.time() if now is None else now
        minute = int(timestamp // 60)
        bucket = self._buckets.get(minute)
        if bucket is None:
            bucket = NetBucket()
            self._buckets[minute] = bucket
            self._prune(timestamp)
        return bucket

    def record_api(self, action: str, latency: float, request_bytes: int = 0,
                   response_bytes: int = 0, success: bool = True,
                   now: float | None = None) -> None:
        """记录一次 OneBot API 调用。"""
        bucket = self._bucket(now)
        bucket.api_count += 1
        if not success:
            bucket.api_fail += 1
        bucket.api_lat_sum += latency
        bucket.api_lat_max = max(bucket.api_lat_max, latency)
        bucket.api_out += max(0, request_bytes)
        bucket.api_in += max(0, response_bytes)
        bucket.actions[action] = bucket.actions.get(action, 0) + 1

    def record_http(self, url: str, latency: float, down_bytes: int = 0,
                    up_bytes: int = 0, success: bool = True,
                    now: float | None = None) -> None:
        """记录一次 HTTP 请求（url 只用于区分来源，不落盘完整地址）。"""
        bucket = self._bucket(now)
        bucket.http_count += 1
        if not success:
            bucket.http_fail += 1
        bucket.http_lat_sum += latency
        bucket.http_lat_max = max(bucket.http_lat_max, latency)
        bucket.http_down += max(0, down_bytes)
        bucket.http_up += max(0, up_bytes)

    def add_system_sample(self, now: float | None, rx: int, tx: int) -> None:
        """用一次整机累计计数（rx/tx）更新当前分钟桶。

        第一次采样只建立基线；超过 MAX_SAMPLE_GAP 或计数器回退时跳过本次差值。
        """
        self.load()
        timestamp = time.time() if now is None else now
        last_time = self._last_sample_time
        last_rx, last_tx = self._last_rx, self._last_tx
        self._last_sample_time = timestamp
        self._last_rx, self._last_tx = rx, tx
        if last_time is None:
            return
        elapsed = timestamp - last_time
        if elapsed <= 0 or elapsed > MAX_SAMPLE_GAP:
            return
        delta_rx, delta_tx = rx - last_rx, tx - last_tx
        if delta_rx < 0 or delta_tx < 0:
            return
        bucket = self._bucket(timestamp)
        bucket.sys_rx += delta_rx
        bucket.sys_tx += delta_tx
        bucket.peak_rx = max(bucket.peak_rx, delta_rx / elapsed)
        bucket.peak_tx = max(bucket.peak_tx, delta_tx / elapsed)

    def flush(self) -> None:
        """把最近 24 小时的桶原子写入磁盘。"""
        self.load()
        self._prune()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "saved_at": int(time.time()),
            "buckets": {str(minute): asdict(bucket) for minute, bucket in sorted(self._buckets.items())},
        }
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.path)

    def summary(self, hours: float = 24, now: float | None = None) -> NetSummary:
        """汇总最近 hours 小时的指标；最忙时段优先按整机流量，其次按 API 次数。"""
        self.load()
        timestamp = time.time() if now is None else now
        cutoff = int(timestamp // 60 - hours * 60)
        result = NetSummary()
        hour_rx: dict[int, int] = defaultdict(int)
        hour_tx: dict[int, int] = defaultdict(int)
        hour_api: dict[int, int] = defaultdict(int)
        hour_actions: dict[int, Counter] = defaultdict(Counter)
        for minute, bucket in self._buckets.items():
            if minute < cutoff:
                continue
            result.sys_rx += bucket.sys_rx
            result.sys_tx += bucket.sys_tx
            result.api_count += bucket.api_count
            result.api_fail += bucket.api_fail
            result.api_lat_sum += bucket.api_lat_sum
            result.api_lat_max = max(result.api_lat_max, bucket.api_lat_max)
            result.api_out += bucket.api_out
            result.api_in += bucket.api_in
            result.http_count += bucket.http_count
            result.http_fail += bucket.http_fail
            result.http_lat_sum += bucket.http_lat_sum
            result.http_lat_max = max(result.http_lat_max, bucket.http_lat_max)
            result.http_down += bucket.http_down
            result.http_up += bucket.http_up
            if bucket.peak_rx > result.peak_rx:
                result.peak_rx = bucket.peak_rx
                result.peak_rx_at = minute * 60
            if bucket.peak_tx > result.peak_tx:
                result.peak_tx = bucket.peak_tx
                result.peak_tx_at = minute * 60
            hour = minute // 60
            hour_rx[hour] += bucket.sys_rx
            hour_tx[hour] += bucket.sys_tx
            hour_api[hour] += bucket.api_count
            for action, count in bucket.actions.items():
                hour_actions[hour][action] += count
        if hour_rx:
            if any(hour_rx.values()) or any(hour_tx.values()):
                busiest = max(hour_rx, key=lambda hour: hour_rx[hour] + hour_tx[hour])
            else:
                busiest = max(hour_api, key=hour_api.get)
            result.busiest_hour_at = busiest * 3600
            result.busiest_hour_rx = hour_rx[busiest]
            result.busiest_hour_tx = hour_tx[busiest]
            result.busiest_hour_api = hour_api[busiest]
        if result.api_count:
            api_busiest = max(hour_api, key=hour_api.get)
            result.api_busiest_hour_at = api_busiest * 3600
            result.api_busiest_hour_count = hour_api[api_busiest]
            result.api_busiest_hour_actions = hour_actions[api_busiest].most_common()
        return result


    def hourly_series(self, hours: int = 6, now: float | None = None) -> list[tuple[float, int, int, int]]:
        """按小时聚合最近 hours 小时，返回 [(小时起始时间, rx, tx, API 次数)]，空小时补 0。"""
        self.load()
        timestamp = time.time() if now is None else now
        current_hour = int(timestamp // 3600)
        start_hour = current_hour - hours + 1
        rx: dict[int, int] = defaultdict(int)
        tx: dict[int, int] = defaultdict(int)
        api: dict[int, int] = defaultdict(int)
        for minute, bucket in self._buckets.items():
            hour = minute // 60
            if start_hour <= hour <= current_hour:
                rx[hour] += bucket.sys_rx
                tx[hour] += bucket.sys_tx
                api[hour] += bucket.api_count
        return [
            (hour * 3600, rx[hour], tx[hour], api[hour])
            for hour in range(start_hour, current_hour + 1)
        ]


    def timeseries(self, hours: float = 24, bin_minutes: int = 5,
                   now: float | None = None) -> list[NetPoint]:
        """按固定分钟桶聚合最近 hours 小时，返回连续序列（空桶补 0），供图表使用。"""
        self.load()
        if bin_minutes <= 0:
            return []
        timestamp = time.time() if now is None else now
        end_minute = int(timestamp // 60)
        start_minute = end_minute - int(hours * 60) + 1
        start_bin = (start_minute // bin_minutes) * bin_minutes
        end_bin = (end_minute // bin_minutes) * bin_minutes
        points: dict[int, NetPoint] = {}
        for minute, bucket in self._buckets.items():
            if minute < start_minute or minute > end_minute:
                continue
            bin_start = (minute // bin_minutes) * bin_minutes
            point = points.get(bin_start)
            if point is None:
                point = NetPoint(at=bin_start * 60)
                points[bin_start] = point
            point.rx += bucket.sys_rx
            point.tx += bucket.sys_tx
            point.api_count += bucket.api_count
            point.api_lat_sum += bucket.api_lat_sum
            point.api_lat_max = max(point.api_lat_max, bucket.api_lat_max)
            point.api_fail += bucket.api_fail
        return [
            points.get(bin_start, NetPoint(at=bin_start * 60))
            for bin_start in range(start_bin, end_bin + 1, bin_minutes)
        ]


# 进程内共享的单例；测试可直接替换本模块的 MONITOR
MONITOR = NetworkMonitor()
