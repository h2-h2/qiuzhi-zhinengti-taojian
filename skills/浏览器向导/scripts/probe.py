# probe.py：登录态探测与 HITL 登录（源自登录态探测方案）
# -*- coding: utf-8 -*-
"""
probe.py - 登录态探测与 HITL 登录（源自登录态探测方案）

- login_probe(page, cfg)      : 运行平台配置里的 logged_in_probe JS（DOM 探测）
- nickname_probe(page, cfg)   : 运行 nickname_probe JS
- url_login_state(url)        : 按 URL 标记（/login、/user/、signin）判断是否停在登录页
- ensure_login(page, cfg,...) : HITL：已登录直接返回昵称；否则打印人工步骤并轮询等待
"""

import sys
import time

POLL_INTERVAL = 2     # 登录态轮询间隔（秒）
LOGIN_TIMEOUT = 300   # 默认等待人工登录上限（秒）


def login_probe(page, cfg):
    """运行平台 logged_in_probe JS。异常时返回 False（不静默失败成"已登录"）。"""
    probe = cfg.get("logged_in_probe")
    if not probe:
        return False
    try:
        return bool(page.evaluate(probe))
    except Exception:
        return False


def nickname_probe(page, cfg):
    probe = cfg.get("nickname_probe", "")
    if not probe:
        return ""
    try:
        return str(page.evaluate(probe) or "").strip()[:32]
    except Exception:
        return ""


def url_login_state(url):
    """按 URL 标记判断登录状态：'login' 停在登录页 / 'ok' 正常页 / 'unknown'。"""
    low = (url or "").lower()
    if any(marker in low for marker in ("/login", "/user/", "signin", "passport")):
        return "login"
    if low.startswith(("http://", "https://")) and low:
        return "ok"
    return "unknown"


def print_hitl_steps(cfg):
    """打印人工登录步骤（PAUSE 引导），人读完照着做。"""
    name = cfg.get("display_name", cfg.get("platform", ""))
    print(f"[PAUSE] 请在浏览器窗口中完成「{name}」登录，我不会代填密码/验证码：", flush=True)
    steps = cfg.get("steps", []) or []
    if not steps:
        steps = ["完成登录后等待本工具探测到登录态"]
    for i, s in enumerate(steps, 1):
        print(f"  {i}. {s}", flush=True)


def ensure_login(page, cfg, timeout=LOGIN_TIMEOUT, poll_interval=POLL_INTERVAL):
    """HITL 登录。

    已登录 -> 返回昵称（可能为空串）。
    未登录 -> 打印人工步骤，轮询探测直到登录或超时；超时打印 {"error": ...} 并返回 None。
    """
    if login_probe(page, cfg):
        return nickname_probe(page, cfg)

    print_hitl_steps(cfg)

    elapsed = 0
    while elapsed < timeout:
        if login_probe(page, cfg):
            nick = nickname_probe(page, cfg)
            print(f"[OK] 登录态确认，昵称: {nick or '（未解析到昵称）'}", flush=True)
            return nick or ""
        time.sleep(poll_interval)
        elapsed += poll_interval

    print(
        '{"error": "登录等待超时（%d秒），未完成「%s」登录，请重试"}' % (
            timeout, cfg.get("display_name", cfg.get("platform", ""))),
        flush=True,
    )
    return None
