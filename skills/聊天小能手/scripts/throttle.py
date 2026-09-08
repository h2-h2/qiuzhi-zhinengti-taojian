# throttle.py：发送节流（数值经实测校准）
# -*- coding: utf-8 -*-
"""
throttle.py - 发送节流（数值经实测校准）

- RequestThrottle     ：发送间隔高斯 mean=120s/std=30s（区间 60-180）；5% 额外 +2~5s；
                        突发惩罚：45s>=6 次 +4~7s、15s>=3 次 +1.2~2.8s
- SendWindowChecker   ：发送时间窗（默认 09:00-18:00）
- ProgressiveBackoff  ：连续错误退避 60/120/1800s，3 次后应停
- should_take_day_off ：5% 概率随机休息日（反模式检测）
"""

import random
import time
from collections import deque
from datetime import datetime


class RequestThrottle:
    """高斯分布 + 突发检测的发送节流器。"""

    def __init__(self, delay_min=60.0, delay_max=180.0):
        self._delay_min = delay_min
        self._delay_max = delay_max
        self._last_request_time = 0.0
        self._recent_times = deque(maxlen=12)

    def wait(self, stop_event=None):
        """阻塞直到可以发下一条。返回 True 表示被停止事件打断。"""
        elapsed = time.time() - self._last_request_time
        mean = (self._delay_min + self._delay_max) / 2
        std = (self._delay_max - self._delay_min) / 4
        base_sleep = max(0.0, random.gauss(mean, std) - elapsed)
        if random.random() < 0.05:
            base_sleep += random.uniform(2.0, 5.0)
        burst = self._burst_penalty()
        total = max(0.0, base_sleep + burst)
        if total > 0:
            if stop_event and stop_event.wait(total):
                return True
            if not stop_event:
                time.sleep(total)
        return bool(stop_event and stop_event.is_set())

    def mark(self):
        now = time.time()
        self._last_request_time = now
        self._recent_times.append(now)

    def _burst_penalty(self):
        if not self._recent_times:
            return 0.0
        now = time.time()
        recent_15s = sum(1 for ts in self._recent_times if now - ts <= 15)
        recent_45s = sum(1 for ts in self._recent_times if now - ts <= 45)
        if recent_45s >= 6:
            return random.uniform(4.0, 7.0)
        if recent_15s >= 3:
            return random.uniform(1.2, 2.8)
        return 0.0


class SendWindowChecker:
    """发送时间窗，如 ["09:00-18:00"]。"""

    def __init__(self, windows=None):
        self._windows = []
        for w in windows or []:
            parts = [p.strip() for p in str(w).split("-")]
            if len(parts) != 2:
                continue
            start = self._parse_time(parts[0])
            end = self._parse_time(parts[1])
            if start and end:
                self._windows.append((start, end))

    def is_active(self, now=None):
        if not self._windows:
            return True
        cur = (now or datetime.now())
        cur_min = cur.hour * 60 + cur.minute
        for start, end in self._windows:
            if start <= cur_min < end:
                return True
        return False

    def next_window_info(self):
        if not self._windows:
            return "无窗口限制"
        cur = datetime.now()
        cur_min = cur.hour * 60 + cur.minute
        for start, end in sorted(self._windows):
            if cur_min < start:
                return f"下个窗口: {start // 60:02d}:{start % 60:02d}"
        first = min(s for s, _ in self._windows)
        return f"今日窗口已过，明日 {first // 60:02d}:{first % 60:02d} 开始"

    @staticmethod
    def _parse_time(s):
        parts = s.split(":")
        if len(parts) == 2:
            try:
                h, m = int(parts[0]), int(parts[1])
                if 0 <= h <= 23 and 0 <= m <= 59:
                    return h * 60 + m
            except ValueError:
                pass
        return None


class ProgressiveBackoff:
    """连续错误退避：1 次 60s、2 次 120s、>=3 次 1800s（30 分钟）并应停。"""

    def __init__(self):
        self._consecutive_errors = 0

    def record_error(self):
        self._consecutive_errors += 1
        if self._consecutive_errors >= 3:
            return 1800.0
        if self._consecutive_errors == 2:
            return 120.0
        return 60.0

    def record_success(self):
        self._consecutive_errors = 0

    @property
    def should_pause_long(self):
        return self._consecutive_errors >= 3


def should_take_day_off(probability=0.05):
    """5% 概率"今天休息"不发消息（反自动化模式）。"""
    return random.random() < probability
