# type.py：真人化逐字输入（同款节奏）
# -*- coding: utf-8 -*-
"""
type.py - 真人化逐字输入（同款节奏）

- 每字符 delay = 25 + rand(0,45) ms
- 标点（，。！？、；：,.!?;:）额外 +70 ms
- 用 keyboard.insert_text 逐字符输入（不经剪贴板，规避输入法/剪贴板特征）
"""

import random
import time

PUNCTUATION = set("，。！？、；：,.!?;:")


def char_delay_ms(char):
    d = 25 + random.randint(0, 45)
    if char in PUNCTUATION:
        d += 70
    return d


def type_humanlike(page, text, config=None, input_selector=""):
    """真人节奏逐字输入到当前聚焦输入框（或指定 selector）。

    config 可覆盖：type.min_delay_ms / type.max_delay_ms（默认 25/70）。
    """
    cfg = config or {}
    type_cfg = cfg.get("type", {}) if isinstance(cfg.get("type"), dict) else {}
    min_delay = int(type_cfg.get("min_delay_ms", 25) or 25)
    max_delay = int(type_cfg.get("max_delay_ms", 70) or 70)

    if input_selector:
        try:
            page.click(input_selector, timeout=10000)
        except Exception:
            pass

    for ch in str(text):
        try:
            page.keyboard.insert_text(ch)
        except Exception:
            # 极端情况回退到普通键入
            page.keyboard.press(ch)
        d = min_delay + random.randint(0, max_delay - min_delay)
        if ch in PUNCTUATION:
            d += 70
        time.sleep(d / 1000.0)


def submit_message(page, send_button_selector=""):
    """提交消息：优先点发送按钮，其次回车（Vue 输入框走 Enter 提交）。"""
    if send_button_selector:
        try:
            page.click(send_button_selector, timeout=5000)
            return True
        except Exception:
            pass
    try:
        page.keyboard.press("Enter")
        return True
    except Exception:
        return False
