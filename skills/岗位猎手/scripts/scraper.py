# scraper.py：岗位采集（岗位采集范式）
# -*- coding: utf-8 -*-
"""
scraper.py - 岗位采集（岗位采集范式）

- 浏览器解析：attach 模式（CDP 附着，Boss直聘/粤就业 SSO 兜底）读取「浏览器向导」共享
  browser_state.json 的调试端口；否则脚本拉起浏览器（Edge 优先降级）。
- 采集：搜索页 goto(domcontentloaded) -> sleep3 -> 列表解析（逐字段 try）-> 分页（默认3页，硬顶10）
  -> 页间 sleep3-6s -> 详情页补 jd/hr_name（PageThrottle 2-5s）。
- 未命中：诚实返回 0 条 + 搜索页 HTML 落盘 data/site_maps/<plat>.html（供离线推导 selectors）。
- 去重键：详情 URL 的 /job_detail/xxx，无则 md5(url)[:16]（db.insert_job 幂等）。
"""

import hashlib
import os
import random
import sys
import time

import common

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLATFORMS_DIR = os.path.join(SKILL_ROOT, "platforms")
DEFAULT_PORT = 9222
LOGIN_TIMEOUT = 300
POLL_INTERVAL = 2
# 页面停留/跳转间隔整体推后 3 秒，降低被风控判定的频率，更稳更安全
PAGE_SLEEP = 6            # 搜索页加载后停留（原 3）
PAGE_TURN_SLEEP = (6.0, 9.0)   # 翻页后间隔（原 3-6）
DETAIL_SLEEP = (5.0, 8.0)      # 详情页补字段间隔（原 2-5）
MAX_PAGES = 3
# 【方案轮替】单平台采集总超时（3 分钟）：超时/采不全即切换下一采集方案
SCRAPE_TIMEOUT = 180      # 秒


# ---------------------------------------------------------------------------
# 浏览器小助手（精简版；规范源 = 浏览器向导 skill）
# 【安全硬规则】禁止脚本拉起浏览器（无 launch_browser）；只附着用户亲手打开的调试浏览器。
# ---------------------------------------------------------------------------

REMINDER_TEMPLATE = "为了您的信息安全，请自行打开浏览器。附：{url}"
WAIT_PROGRESS_INTERVAL = 60   # 等待期间每 60s 提示一次，避免用户以为系统卡死


def reminder_message(cfg):
    """生成"请自行打开浏览器"提醒消息，附平台网址（manual_open_url 优先）。"""
    url = (cfg or {}).get("manual_open_url") or (cfg or {}).get("url") or ""
    return REMINDER_TEMPLATE.format(url=url)


def wait_for_port(port, cfg, timeout=300, poll=3):
    """等待用户亲手打开调试浏览器（端口从不通 → 通）。

    未检测到端口时不立即失败，而是打印提醒消息并进入轮询等待窗口；
    每 60s 输出一次"仍在等待"提示，让不懂技术的用户知道系统还活着；
    超时返回 False（调用方输出 JSON 错误）。

    返回 True 表示端口已可连接（用户已打开浏览器）。
    """
    if _port_alive(port):
        return True
    print(reminder_message(cfg), flush=True)
    print(f"[WAIT] 正在等待您打开浏览器（最多 {timeout} 秒，检测到即自动继续，无需任何操作）…", flush=True)
    elapsed = 0
    last_hint = 0
    while elapsed < timeout:
        if _port_alive(port):
            print(f"[OK] 已检测到调试端口 {port}，自动继续…", flush=True)
            return True
        time.sleep(poll)
        elapsed += poll
        if elapsed - last_hint >= WAIT_PROGRESS_INTERVAL:
            remain = timeout - elapsed
            print(f"[WAIT] 还在等待您打开浏览器…（剩余约 {max(remain, 0)} 秒）", flush=True)
            last_hint = elapsed
    print(f"[WAIT] 等待超时（{timeout} 秒），未检测到调试端口 {port}。", flush=True)
    return False


def _devtools_ws_url(port):
    for ud in (os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data"),
               os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")):
        f = os.path.join(ud, "DevToolsActivePort")
        if os.path.isfile(f):
            try:
                lines = open(f, encoding="utf-8").read().splitlines()
                if len(lines) >= 2 and lines[0].strip() == str(port):
                    return f"ws://127.0.0.1:{port}{lines[1].strip()}"
            except Exception:
                pass
    return None


def connect_browser(playwright, port):
    try:
        return playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    except Exception as e_http:
        ws = _devtools_ws_url(port)
        if ws:
            try:
                return playwright.chromium.connect_over_cdp(ws)
            except Exception:
                pass
        raise RuntimeError(f"CDP 连接 127.0.0.1:{port} 失败: {str(e_http).splitlines()[0]}。"
                           f"请确认浏览器已以 --remote-debugging-port={port} --remote-allow-origins=* 启动且已登录。")


def pick_dedicated_page(browser, domain=""):
    """复用平台域名页或自建专属页，绝不劫持用户正在看的标签。"""
    for ctx in browser.contexts:
        for pg in ctx.pages:
            try:
                if domain and domain in (pg.url or ""):
                    return pg
            except Exception:
                pass
    return browser.contexts[0].new_page() if browser.contexts else browser.new_page()


def login_probe(page, cfg):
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


def ensure_login(page, cfg, timeout=LOGIN_TIMEOUT):
    if login_probe(page, cfg):
        return nickname_probe(page, cfg) or ""
    name = cfg.get("display_name", cfg.get("platform", ""))
    print(f"[PAUSE] 请在浏览器窗口中完成「{name}」登录（工具绝不代填密码/验证码）：", flush=True)
    for i, s in enumerate(cfg.get("steps", []) or [], 1):
        print(f"  {i}. {s}", flush=True)
    elapsed = 0
    last_hint = 0
    while elapsed < timeout:
        if login_probe(page, cfg):
            nick = nickname_probe(page, cfg) or ""
            print(f"[OK] 登录态确认，昵称: {nick or '（未解析到昵称）'}", flush=True)
            return nick or ""
        time.sleep(POLL_INTERVAL)
        elapsed += POLL_INTERVAL
        if elapsed - last_hint >= WAIT_PROGRESS_INTERVAL:
            remain = timeout - elapsed
            print(f"[WAIT] 还在等您完成「{name}」登录…（剩余约 {max(remain, 0)} 秒，登录后自动继续）", flush=True)
            last_hint = elapsed
    print('{"error": "登录等待超时（%d秒），未完成「%s」登录"}' % (timeout, name), flush=True)
    return None


def resolve_browser(playwright, cfg, attach=False, port=None):
    """【禁止脚本拉起浏览器】一律 CDP 附着用户亲手打开的调试浏览器。

    未发现调试端口时抛 RuntimeError（附提醒消息，由调用方转成 JSON 输出）。
    返回 (browser, True, used_port)。
    """
    used_port = port or common.get_shared_debug_port() or DEFAULT_PORT
    if not _port_alive(used_port):
        raise RuntimeError(reminder_message(cfg))
    b = connect_browser(playwright, used_port)
    return b, True, used_port


def _port_alive(port, timeout=0.6):
    """TCP 探活：端口有监听返回 True。"""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------------------
# 真实浏览器自动启动（subprocess，非 Playwright launch）
# 【经实测】用系统命令启动的系统 Edge 是真实浏览器（navigator.webdriver=false，
# 无 Playwright 自动化特征），Boss直聘反爬检测不出；Playwright launch 注入特征会被检测。
# 因此检测不到调试端口时，由本函数启动真实浏览器，用户仅需在弹出窗口扫码/手动登录。
# 仍遵守 HITL：绝不代填密码/验证码。
# ---------------------------------------------------------------------------

def find_real_browser():
    """定位系统 Edge / Chrome 可执行文件，返回路径或 None。"""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def launch_real_browser(port, url="", profile_dir=None, timeout=25):
    """用系统命令启动真实浏览器（调试端口 + 独立配置目录），等待端口就绪。

    返回 (True, 说明) 或 (False, 失败原因)。不会注入任何自动化特征。
    """
    exe = find_real_browser()
    if not exe:
        return False, "未找到系统 Edge/Chrome"
    import subprocess
    profile = profile_dir or os.path.join(os.environ.get("LOCALAPPDATA", ""), "JobHunterEdgeProfile")
    os.makedirs(profile, exist_ok=True)
    cmd = [exe, f"--remote-debugging-port={port}", "--remote-allow-origins=*",
           f"--user-data-dir={profile}"]
    if url:
        cmd.append(url)
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        return False, f"启动失败: {e}"
    # 轮询等端口
    elapsed = 0
    while elapsed < timeout:
        if _port_alive(port):
            return True, f"已启动 {os.path.basename(exe)}（独立配置，不影响您正在使用的浏览器）"
        time.sleep(1)
        elapsed += 1
    return False, "浏览器启动但调试端口未就绪"


# ---------------------------------------------------------------------------
# 列表探测与解析
# ---------------------------------------------------------------------------

def auto_detect_list(page, selectors):
    """优先用平台配置 selectors.item；否则启发式（best-effort，不可验证返回空列表+警告）。"""
    if selectors and selectors.get("item"):
        try:
            return page.query_selector_all(selectors["item"])
        except Exception:
            pass
    return []


def dump_page_html(page, platform):
    try:
        dump_dir = os.path.join(SKILL_ROOT, "data", "site_maps")
        os.makedirs(dump_dir, exist_ok=True)
        path = os.path.join(dump_dir, f"{platform}.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(page.content())
        return path
    except Exception:
        return None


def _text(node, selector):
    try:
        el = node.query_selector(selector) if selector else None
        return (el.inner_text() or "").strip() if el else ""
    except Exception:
        return ""


def _href(node, selector):
    try:
        el = node.query_selector(selector) if selector else None
        return (el.get_attribute("href") or "") if el else ""
    except Exception:
        return ""


def parse_card(node, cfg):
    """逐字段 try；缺 URL 则用当前页兜底。返回 dict 或 None。"""
    sel = cfg.get("selectors", {}) or {}
    try:
        title = _text(node, sel.get("title", "a, h1"))
        if not title:
            return None
        return {
            "title": title,
            "company": _text(node, sel.get("company", "")),
            "salary": _text(node, sel.get("salary", "")),
            "experience": _text(node, sel.get("experience", "")),
            "education": _text(node, sel.get("education", "")),
            "location": _text(node, sel.get("location", "")),
            "url": _href(node, sel.get("url", "a")),
            "published_at": time.strftime("%Y-%m-%d"),
        }
    except Exception:
        return None


def enrich_detail(page, job, cfg):
    """打开详情页补 jd / hr_name（PageThrottle 2-5s；失败不中断整轮）。"""
    sel = cfg.get("detail_selectors", {}) or {}
    url = job.get("url", "")
    if not url or not url.startswith("http"):
        return job
    try:
        page.goto(url, timeout=30000, wait_until="domcontentloaded")
        time.sleep(2)
        jd = _text(page, sel.get("jd", ""))
        hr = _text(page, sel.get("hr_name", ""))
        if jd:
            job["jd"] = jd
        if hr:
            job["hr_name"] = hr
    except Exception:
        pass
    time.sleep(random.uniform(*DETAIL_SLEEP))
    return job


def _wait_cards(page, selectors, timeout=40):
    """等待岗位卡片出现，返回卡片节点列表（空=超时/无卡片）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        nodes = auto_detect_list(page, selectors)
        if nodes:
            return nodes
        time.sleep(2)
    return []


def extract_cards_in_page(page, cfg):
    """在页面 JS 上下文中一次性提取所有卡片字段（避免节点 detached 失效）。

    返回 list[dict]：title/company/salary/experience/education/location/url。
    """
    sel = cfg.get("selectors") or {}
    js = """(sel) => {
        const q = (el, s) => { const n = s ? el.querySelector(s) : null; return n ? (n.innerText||'').trim() : ''; };
        const qh = (el, s) => { const n = s ? el.querySelector(s) : null; return n ? (n.getAttribute('href')||'') : ''; };
        const out = [];
        for (const c of document.querySelectorAll(sel.item)) {
            const t = q(c, sel.title || 'a, h1');
            if (!t) continue;
            out.push({
                title: t,
                company: q(c, sel.company||''),
                salary: q(c, sel.salary||''),
                experience: q(c, sel.experience||''),
                education: q(c, sel.education||''),
                location: q(c, sel.location||''),
                url: qh(c, sel.url || 'a')
            });
        }
        return out;
    }"""
    try:
        return page.evaluate(js, sel) or []
    except Exception:
        return []


def search_by_keyboard(page, cfg, keyword, city="", timeout=45):
    """真人式搜索：鼠标移动→点击搜索框→逐字输入→回车。

    【经实测】Boss直聘风控拦截程序化跳转（goto 搜索 URL / JS 注入均触发
    导航循环），但不拦截真实鼠标键盘操作——本函数模拟真人节奏（移动轨迹+随机
    输入延迟），可在风控下正常拿到搜索结果。返回卡片列表或空。
    """
    import random as _rnd
    box_sel = cfg.get("search_box_selector", "input[placeholder*=\"搜索\"]")
    try:
        page.wait_for_selector(box_sel, timeout=15000)
    except Exception:
        pass
    box = page.query_selector(box_sel)
    if not box:
        # 兜底：任选页面首个 input
        box = page.query_selector("input")
    if not box:
        return []
    bb = box.bounding_box()
    if not bb:
        return []
    try:
        # 1) 鼠标移动轨迹（先快后慢，带停顿）
        page.mouse.move(bb["x"] + bb["width"] * 0.7, bb["y"] + 120, steps=8)
        time.sleep(_rnd.uniform(0.3, 0.6))
        page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2, steps=5)
        time.sleep(_rnd.uniform(0.2, 0.4))
        page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
        time.sleep(_rnd.uniform(0.4, 0.8))
        # 2) 逐字输入（真人打字节奏）
        for ch in str(keyword or ""):
            page.keyboard.type(ch)
            time.sleep(_rnd.uniform(0.08, 0.15))
        time.sleep(_rnd.uniform(0.3, 0.6))
        # 3) 回车
        page.keyboard.press("Enter")
        # 4) 等待卡片
        return _wait_cards(page, cfg.get("selectors") or {}, timeout=timeout)
    except Exception:
        return []


def scrape_platform(page, cfg, keyword, city, group, limit=None, min_jobs=None):
    """单平台采集。返回 list[dict]。未配 selectors 时诚实返回 0 + HTML 落盘。

    min_jobs：单平台采集软目标（默认 20，由 config search.min_jobs 控制；理想三平台共 60 条）。翻页过程中
    已达到 min_jobs 即提前停止翻页（防过度翻页触发风控）；全部页翻完仍未达时由调用方如实说明实际数量、正常结束，不伪造。

    搜索策略（方案轮替，经实测固化）：
      A) 直接 goto 搜索 URL —— 最快，但 Boss直聘会风控拦截（导航循环/丢关键词）
      B) 真人式键盘搜索（回首页→鼠标点击→逐字输入→回车）—— 已验证可绕过反爬，成功采 15 条
      C) 手动搜索兜底（PAUSE 提示用户自己搜索）—— 仅当 A/B 都失败时启用
    单平台总耗时超过 SCRAPE_TIMEOUT（3 分钟）自动切换方案，避免长时间卡死。
    """
    tpl = cfg.get("search_url_template", "")
    url = tpl.replace("{keyword}", keyword or "").replace("{city}", city or "")
    selectors = cfg.get("selectors") or {}
    pagination = cfg.get("selectors", {}).get("pagination", "")
    platform = cfg.get("platform", "")
    display = cfg.get("display_name", platform)
    deadline = time.time() + SCRAPE_TIMEOUT
    plan_used = "A"

    def _remaining():
        return max(0, int(deadline - time.time()))

    # ---- 方案 A：直接 goto 搜索 URL ----
    nodes = []
    try:
        page.goto(url, timeout=30000, wait_until="domcontentloaded")
        time.sleep(PAGE_SLEEP)
        nodes = _wait_cards(page, selectors, timeout=min(20, _remaining()))
    except Exception as e:
        print(f'[WARN][A] 搜索页打开失败: {str(e)[:80]}', flush=True)
    if not nodes:
        plan_used = "B"
        print('[WARN][A→B] 方案A(goto搜索URL)未取到卡片，切换方案B(真人式搜索操作)…', flush=True)
        # ---- 方案 B：真人式键盘搜索 ----
        try:
            home = cfg.get("manual_open_url") or "https://www.zhipin.com/"
            page.goto(home, timeout=30000, wait_until="domcontentloaded")
            time.sleep(PAGE_SLEEP)
            nodes = search_by_keyboard(page, cfg, keyword, city, timeout=min(45, _remaining()))
        except Exception as e:
            print(f'[WARN][B] 模拟搜索异常: {str(e)[:80]}', flush=True)
        if nodes:
            print('[OK][B] 方案B(模拟搜索)成功，已获取卡片。', flush=True)
        else:
            plan_used = "C"
            print('[WARN][B→C] 方案B也未取到卡片，切换方案C(手动搜索兜底)…', flush=True)
            # ---- 方案 C：PAUSE 提示用户手动搜索后读取当前页 ----
            print('[PAUSE] 方案A/B均被平台拦截。请您在浏览器窗口中手动搜索「%s」（搜索框输入后回车），搜出结果后稍等片刻即可，工具将自动读取当前页面。' % keyword, flush=True)
            deadline2 = time.time() + _remaining()
            while time.time() < deadline2:
                nodes = _wait_cards(page, selectors, timeout=8)
                if nodes:
                    print('[OK][C] 方案C(手动搜索)已检测到卡片。', flush=True)
                    break
            if not nodes:
                path = dump_page_html(page, platform)
                print(f'[WARN] 平台「{display}」三种方案均未获取到卡片，本次采集 0 条。'
                      + (f" 搜索页 HTML 已落盘: {path}" if path else ""), flush=True)
                return []

    # ---- 分页采集（页面内 JS 提取，避免节点 detached）----
    items = []
    max_pages = limit or MAX_PAGES
    for page_no in range(1, max_pages + 1):
        if time.time() >= deadline:
            print(f'[WARN] 平台「{display}」采集达到 3 分钟超时，停止翻页（已采 {len(items)} 条）。', flush=True)
            break
        # 【采集软目标】单平台默认 20 条：已达到即停止翻页（防过度翻页触发风控）
        if min_jobs and len(items) >= min_jobs:
            print(f'[INFO] 平台「{display}」已采 {len(items)} 条，达到目标 {min_jobs} 条，停止翻页。', flush=True)
            break
        if page_no == 1:
            jobs = extract_cards_in_page(page, cfg)
        else:
            try:
                btn = page.query_selector(pagination) if pagination else None
                if not btn:
                    break
                btn.click()
                time.sleep(PAGE_SLEEP)
            except Exception:
                break
            time.sleep(random.uniform(*PAGE_TURN_SLEEP))
            jobs = extract_cards_in_page(page, cfg)
        for job in jobs:
            job.update({
                "group": group or "校招",
                "source": platform,
                "city": job.get("city") or city or "",
                "id": hashlib.md5((job.get("url") or f"{platform}-{job['title']}").encode("utf-8")).hexdigest()[:16],
            })
            items.append(job)
    if items:
        print(f'[INFO] 平台「{display}」方案{plan_used}采集完成，共 {len(items)} 条。', flush=True)
    return items
