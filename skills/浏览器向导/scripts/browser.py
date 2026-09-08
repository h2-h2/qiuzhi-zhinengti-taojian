# browser.py：浏览器能力层（attach-only 哲学，源自 JobHunterCollector / GetXiaoyuAIToken）
# -*- coding: utf-8 -*-
"""
browser.py - 浏览器能力层（attach-only 哲学，源自 JobHunterCollector / GetXiaoyuAIToken）

职责：
  - discover_chrome_port()   ：发现本机已开启远程调试的浏览器端口（TCP 探活 + DevToolsActivePort 文件）
  - wait_for_debug_port()    ：轮询等待用户**手动打开**浏览器（PAUSE）
  - connect_browser()        ：CDP 附着已调试端口（HTTP 发现失败回退 DevToolsActivePort ws 直连）
  - pick_dedicated_page()    ：复用平台域名页或自建专属页，绝不劫持用户正在看的标签
  - open_new_tab()           ：后台新开标签页（供采集/聊天用）
  - check_page_available()   ：空页 / "访问的页面不存在" / "Oops!" 检测

【安全硬规则】禁止通过脚本拉起浏览器（本模块**没有** launch_browser）。
浏览器必须由用户**亲手打开**；工具只做 CDP 附着（attach-only）。
用户未打开时输出提醒消息："为了您的信息安全，请自行打开浏览器。附：<平台网址>"
"""

import os
import socket
import sys
import time

# Windows 控制台 UTF-8 输出（GetXiaoyuAIToken 同款）
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
elif sys.stdout and hasattr(sys.stdout, "buffer"):
    import io
    _orig_stdout = sys.stdout  # 持有旧引用，避免其被 GC 时关闭底层 buffer
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

DEFAULT_PORTS = [9222, 9229, 9333]

# 提醒消息模板（主控「求职管家」发送；工具侧缺浏览器时也用它）
REMINDER_TEMPLATE = "为了您的信息安全，请自行打开浏览器。附：{url}"


def reminder_message(cfg):
    """生成"请自行打开浏览器"提醒消息，附平台网址（manual_open_url 优先，其次 url）。"""
    url = (cfg or {}).get("manual_open_url") or (cfg or {}).get("url") or ""
    return REMINDER_TEMPLATE.format(url=url)


# ---------------------------------------------------------------------------
# 端口发现
# ---------------------------------------------------------------------------

def _tcp_probe(port, host="127.0.0.1", timeout=0.6):
    """TCP 探活：端口有监听返回 True。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _read_devtools_active_port(port):
    """读取 DevToolsActivePort 文件（仅当浏览器以 --remote-debugging-port 启动才生成）。

    返回 (ws_url) 或 None。行1=端口，行2=/devtools/browser/<id>。
    """
    user_data_dirs = [
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data"),
    ]
    for ud in user_data_dirs:
        f = os.path.join(ud, "DevToolsActivePort")
        if not os.path.isfile(f):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            if len(lines) >= 2 and lines[0].strip() == str(port):
                return f"ws://127.0.0.1:{port}{lines[1].strip()}"
        except Exception:
            continue
    return None


def discover_chrome_port(ports=None):
    """发现本机已开启远程调试的浏览器端口。

    先 TCP 探活候选端口，再读 DevToolsActivePort 文件兜底（某些 Edge 实例 HTTP 发现接口坏掉）。
    返回 int|None。只读探测，不修改任何状态。
    """
    for port in (ports or DEFAULT_PORTS):
        if _tcp_probe(port):
            return port
    for port in (ports or DEFAULT_PORTS):
        if _read_devtools_active_port(port):
            return port
    return None


def wait_for_debug_port(timeout=300, ports=None, poll_interval=2):
    """轮询等待用户**手动打开**调试浏览器（PAUSE 等待）。

    返回发现的端口 int，超时返回 None。绝不代替用户打开浏览器。
    """
    elapsed = 0
    while elapsed < timeout:
        port = discover_chrome_port(ports)
        if port:
            return port
        time.sleep(poll_interval)
        elapsed += poll_interval
    return None


def hint_cdp_failure(port, err_text):
    """把 CDP 连接失败的常见根因翻译成可操作提示（打印到 stderr，不抛出）。"""
    first = (err_text or "未知错误").splitlines()[0] if err_text else "未知错误"
    msg = (
        f"[CDP] 连接 127.0.0.1:{port} 失败：{first}\n"
        "  常见根因与修复：\n"
        "  1) 403 Forbidden：浏览器启动未带 --remote-allow-origins=*，新版 Edge/Chrome 会拦截外部 DevTools 连接。\n"
        "     -> 完全退出浏览器后，用以下命令重启（沿用原 User Data，登录态不丢）：\n"
        '       "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" '
        f"--remote-debugging-port={port} --remote-allow-origins=* "
        '--user-data-dir="%LOCALAPPDATA%\\Microsoft\\Edge\\User Data"\n'
        "  2) 404 / 无监听：浏览器没以 --remote-debugging-port 启动，或端口被别的实例占用。\n"
        f"     -> 确认浏览器确实带了该参数启动，且 netstat 看到 127.0.0.1:{port} LISTENING。"
    )
    print(msg, file=sys.stderr, flush=True)


def connect_browser(playwright, port=9222):
    """CDP 附着本机已以 --remote-debugging-port 启动的浏览器（attach-only）。

    优先标准 HTTP 发现；若 /json/version 返回 404（某些 Edge 实例），回退读 DevToolsActivePort 直连 ws。
    """
    try:
        return playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    except Exception as e_http:
        ws = _read_devtools_active_port(port)
        if ws:
            try:
                return playwright.chromium.connect_over_cdp(ws)
            except Exception as e_ws:
                hint_cdp_failure(port, str(e_ws))
                raise
        hint_cdp_failure(port, str(e_http))
        raise


# ---------------------------------------------------------------------------
# 页面管理（安全关键：绝不动用户的标签）
# ---------------------------------------------------------------------------

def pick_dedicated_page(browser, domain=""):
    """挑一个合适的页面：**绝不动用户的已有标签**。

    规则：若已存在匹配平台域名的页则复用（它是工具自建的）；否则在第一个 context 里**新开专属页**。
    """
    for ctx in browser.contexts:
        for pg in ctx.pages:
            try:
                if domain and domain in (pg.url or ""):
                    return pg
            except Exception:
                pass
    if browser.contexts:
        return browser.contexts[0].new_page()
    return browser.new_page()


def open_new_tab(browser, url, background=True):
    """后台新开标签页访问 URL（带完整 Cookie/登录态/指纹）。返回 page 或 None。"""
    try:
        if browser.contexts:
            page = browser.contexts[0].new_page()
        else:
            page = browser.new_page()
        page.goto(url, timeout=30000, wait_until="domcontentloaded")
        return page
    except Exception:
        return None


def check_page_available(page):
    """空页 / 失效页检测（sender.py 同款）。返回 (ok, error_code)。"""
    try:
        title = (page.title() or "")
        text = ""
        try:
            text = page.evaluate("document.body ? document.body.innerText : ''") or ""
        except Exception:
            pass
        if (
            "访问的页面不存在" in title
            or "您访问的页面不存在" in text
            or "Oops!" in text
        ):
            return False, "job_page_unavailable"
        state = page.evaluate("document.readyState")
        if state and state != "complete":
            # 等待 complete 由调用方控制；此处仅探测
            pass
        return True, ""
    except Exception:
        return False, "page_evaluate_failed"
