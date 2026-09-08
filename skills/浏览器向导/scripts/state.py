# state.py：共享登录态配置（browser_state.json）读写
# -*- coding: utf-8 -*-
"""
state.py - 共享登录态配置（browser_state.json）读写

本 Skill 是 browser_state.json 的**唯一写方**；「聊天小能手」「岗位猎手」只读。
token 仍以 GetXiaoyuAIToken/assets/config.json 为唯一来源（哪个稳定用哪个），此处只记录引用。
"""

import json
import os
import sys
import time

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_ROOT = os.path.dirname(SKILL_ROOT)
DEFAULT_STATE_PATH = os.path.join(SKILL_ROOT, "assets", "browser_state.json")

# 其他 skill / 外部工具查找本状态文件的候选路径（含项目级与用户级）
WORKSPACE_SKILLS = os.path.join(SKILLS_ROOT, "浏览器向导", "assets", "browser_state.json")
USER_SKILLS = os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "浏览器向导", "assets", "browser_state.json")


def _empty_state():
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return {
        "version": 1,
        "updated_at": now,
        "browser": {"channel": "", "debug_port": None, "cdp_url": "", "attach_only": True, "connected_at": ""},
        "platforms": {},
        "xiaoyuai": {"config_ref": "", "has_token": False, "source": "GetXiaoyuAIToken"},
    }


def find_browser_state():
    """多路径查找 browser_state.json：env -> 本 Skill -> 项目级 -> 用户级。返回路径或 None。"""
    candidates = [
        os.environ.get("BROWSER_STATE_PATH", ""),
        DEFAULT_STATE_PATH,
        WORKSPACE_SKILLS,
        USER_SKILLS,
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def load_browser_state():
    """读取状态；文件不存在/损坏时返回空结构（不崩溃）。"""
    path = find_browser_state()
    if path:
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return _empty_state()


def save_browser_state(data=None, path=None):
    """写入状态（唯一写方）。返回写入路径。"""
    state = data if data is not None else _empty_state()
    state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    target = path or DEFAULT_STATE_PATH
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    return target


def _ensure_platform(state, platform):
    if "platforms" not in state or not isinstance(state["platforms"], dict):
        state["platforms"] = {}
    if platform not in state["platforms"] or not isinstance(state["platforms"][platform], dict):
        state["platforms"][platform] = {"logged_in": False, "nickname": "", "verified_at": 0}
    return state["platforms"][platform]


def mark_logged_in(platform, nickname=""):
    state = load_browser_state()
    p = _ensure_platform(state, platform)
    p["logged_in"] = True
    p["nickname"] = nickname or p.get("nickname", "")
    p["verified_at"] = int(time.time())
    save_browser_state(state)
    return find_browser_state() or DEFAULT_STATE_PATH


def mark_logged_out(platform):
    state = load_browser_state()
    p = _ensure_platform(state, platform)
    p["logged_in"] = False
    p["nickname"] = ""
    p["verified_at"] = 0
    save_browser_state(state)
    return find_browser_state() or DEFAULT_STATE_PATH


def set_browser_info(channel, debug_port, connected_at=""):
    state = load_browser_state()
    state["browser"] = {
        "channel": channel or "",
        "debug_port": debug_port,
        "cdp_url": f"http://127.0.0.1:{debug_port}" if debug_port else "",
        "attach_only": True,
        "connected_at": connected_at or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    save_browser_state(state)
    return find_browser_state() or DEFAULT_STATE_PATH


def is_logged_in(platform):
    state = load_browser_state()
    return bool(state.get("platforms", {}).get(platform, {}).get("logged_in"))


def get_debug_port():
    state = load_browser_state()
    port = state.get("browser", {}).get("debug_port")
    if port:
        try:
            return int(port)
        except (TypeError, ValueError):
            return None
    return None


def set_xiaoyuai_ref(config_ref, has_token):
    state = load_browser_state()
    state["xiaoyuai"] = {
        "config_ref": config_ref or "",
        "has_token": bool(has_token),
        "source": "GetXiaoyuAIToken",
    }
    save_browser_state(state)
    return find_browser_state() or DEFAULT_STATE_PATH
