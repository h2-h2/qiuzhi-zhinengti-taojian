# cdp_client.py：岗位猎手 CDP 代理客户端（zhipin 反爬专用通道）
# -*- coding: utf-8 -*-
"""
cdp_client.py - 岗位猎手 CDP 代理客户端（zhipin 反爬专用通道）

背景：Boss直聘 风控升级，Playwright connect_over_cdp 直连会被检测
（页面 JS 清空 DOM → 39 字节白屏）。经借鉴 行业方案验证：
**纯 Node CDP 代理（HTTP↔CDP 桥，Port Guard 拦截调试端口探测）不被检测，
页面正常渲染、卡片可采**（15 条实测通过）。

本模块提供零依赖 HTTP 客户端（urllib），对应 scripts/runtime/cdp-proxy.mjs 的接口：
  GET  /health           -> {"status":"ok","connected":true,...}
  GET  /targets          -> [{"targetId","url","title",...}]
  GET  /new?url=         -> {"targetId":"..."}
  GET  /navigate?target=&url=
  POST /eval?target=     body=JS 表达式（裸文本）-> {"value":...}
  POST /click?target=    body={"selector":"..."}
  GET  /scroll?target=&y=&direction=
  GET  /info?target=     -> {"title","url","ready"}
"""
import json
import os
import subprocess
import sys
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import URLError

# CDP 代理默认地址与端口（与 cdp-proxy.mjs 的 PORT 默认一致）
PROXY_HOST = os.environ.get("CDP_PROXY_HOST", "127.0.0.1")
PROXY_PORT = int(os.environ.get("CDP_PROXY_PORT", "3456"))
PROXY_BASE = f"http://{PROXY_HOST}:{PROXY_PORT}"

# 岗位猎手 runtime 目录（cdp-proxy.mjs 所在处）
RUNTIME_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime")
RUNTIME_JS = os.path.join(RUNTIME_DIR, "cdp-proxy.mjs")


def _http(method, path, body=None, timeout=30):
    """发 HTTP 请求，返回解析后的 dict；失败返回 {"error": ...}。"""
    url = PROXY_BASE + path
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = Request(url, data=data, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except URLError as e:
        return {"error": f"CDP 代理请求失败: {e.reason}"}
    except Exception as e:
        return {"error": f"CDP 代理请求异常: {e}"}


def ensure_proxy():
    """确保 CDP 代理已启动（幂等）：先探活，未启动则拉起 node cdp-proxy.mjs。"""
    # 1) 探活
    h = _http("GET", "/health", timeout=5)
    if not h.get("error") and h.get("status") == "ok":
        return h, None

    # 2) 未启动 → 用 node 拉起（后台进程，stderr 留日志便于排查）
    if not os.path.exists(RUNTIME_JS):
        return None, f"未找到 runtime: {RUNTIME_JS}"
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    else:
        startupinfo = None
    log_path = os.path.join(RUNTIME_DIR, "cdp-proxy.log")
    log_f = open(log_path, "a", encoding="utf-8")
    try:
        subprocess.Popen(
            ["node", RUNTIME_JS],
            stdout=log_f, stderr=log_f, stdin=subprocess.DEVNULL,
            startupinfo=startupinfo, close_fds=(sys.platform != "win32"),
        )
    except FileNotFoundError:
        log_f.close()
        return None, "未找到 node 可执行文件。请安装 Node.js 22+（cdp-proxy.mjs 依赖内置 WebSocket）。"

    # 3) 轮询等待就绪（最多 8 秒）
    for _ in range(16):
        time.sleep(0.5)
        h = _http("GET", "/health", timeout=3)
        if not h.get("error") and h.get("status") == "ok":
            return h, None
    log_f.close()
    return None, "CDP 代理启动超时，请查看 scripts/runtime/cdp-proxy.log"


def proxy_ready():
    """返回 (ok, health_or_error)。"""
    return ensure_proxy()


def health():
    return _http("GET", "/health")


def targets():
    """列出所有页面 target。"""
    return _http("GET", "/targets")


def find_page(url_contains):
    """按 URL 子串找页面 target，返回 dict 或 None。"""
    t = targets()
    if isinstance(t, dict) and t.get("error"):
        return None
    if not isinstance(t, list):
        return None
    for page in t:
        if url_contains in page.get("url", ""):
            return page
    return None


def new_tab(url=""):
    """新开标签页，返回 targetId 或 None。"""
    if url:
        r = _http("GET", f"/new?url={quote(url, safe='')}")
    else:
        r = _http("GET", "/new")
    return r.get("targetId") if not r.get("error") else None


def navigate(target_id, url, wait_ready=True, timeout=30):
    """导航页面。可选等待 ready=complete。"""
    r = _http("GET", f"/navigate?target={target_id}&url={quote(url, safe='')}", timeout=timeout)
    if r.get("error"):
        return False
    if wait_ready:
        deadline = time.time() + timeout
        while time.time() < deadline:
            info = info_page(target_id)
            if info and info.get("ready") == "complete":
                return True
            time.sleep(0.8)
    return True


def eval_js(target_id, expression, timeout=30):
    """执行 JS，返回结果 value（字符串/数字/JSON 原文）。"""
    r = _http("POST", f"/eval?target={target_id}", body=expression, timeout=timeout)
    if r.get("error"):
        return None
    return r.get("value")


def eval_js_json(target_id, expression, timeout=30):
    """执行返回 JSON 字符串的 JS，解析为 Python 对象。"""
    val = eval_js(target_id, expression, timeout=timeout)
    if val is None:
        return None
    try:
        return json.loads(val)
    except (json.JSONDecodeError, TypeError):
        return None


def click(target_id, selector):
    """DOM click。"""
    r = _http("POST", f"/click?target={target_id}", body=json.dumps({"selector": selector}))
    return not r.get("error")


def type_text(target_id, text, human=True):
    """CDP trusted input 输入文本（Input.insertText，能触发 Vue/contenteditable）。
    返回 (ok, error_or_None)。
    """
    q = "&human=1" if human else ""
    r = _http("POST", f"/type?target={target_id}{q}", body=text)
    if r.get("error"):
        return False, r.get("error")
    return True, None


def scroll(target_id, y=0, direction=""):
    r = _http("GET", f"/scroll?target={target_id}&y={y}&direction={direction}")
    return not r.get("error")


def info_page(target_id):
    return _http("GET", f"/info?target={target_id}")


def wait_for_load(target_id, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = info_page(target_id)
        if info and info.get("ready") == "complete":
            return True
        time.sleep(0.5)
    return False


# ---------------------------------------------------------------------------
# zhipin 专用：搜索页卡片提取 JS（selectors 与 platforms/zhipin.json 对齐）
# ---------------------------------------------------------------------------

JS_EXTRACT_CARDS = """
(() => {
    const cards = document.querySelectorAll('li.job-card-box');
    const out = [];
    for (const c of cards) {
        const nameEl = c.querySelector('.job-name');
        if (!nameEl) continue;
        const href = nameEl.getAttribute('href') || '';
        if (!href) continue;
        // 公司名在 .boss-name（经实测）；薪资 span 未登录态为空，保留原始
        const bossEl = c.querySelector('.boss-name');
        const compEl = c.querySelector('.company-name');
        const tags = c.querySelectorAll('.tag-list li');
        out.push({
            title: (nameEl.textContent || '').trim(),
            salary: (c.querySelector('.job-salary') || {}).textContent ? c.querySelector('.job-salary').textContent.trim() : '',
            company: (bossEl && bossEl.textContent) ? bossEl.textContent.trim() : (compEl ? compEl.textContent.trim() : ''),
            experience: tags[0] ? tags[0].textContent.trim() : '',
            education: tags[1] ? tags[1].textContent.trim() : '',
            boss: (bossEl || {}).textContent ? bossEl.textContent.trim() : '',
            location: (c.querySelector('.company-location') || {}).textContent ? c.querySelector('.company-location').textContent.trim() : '',
            url: href
        });
    }
    return JSON.stringify(out);
})()
"""

JS_PAGE_LEN = "document.documentElement.outerHTML.length"


# ---------------------------------------------------------------------------
# 详情页提取 JS（移植自 JS_EXTRACT_DETAIL，适配岗位猎手字段）
# 提取：标题/薪资/经验/学历/JD/公司/公司规模/行业/HR姓名/HR职位/HR活跃
# 注意：详情页薪资同样是 iconfont 私有字符，提取后需 clean_salary() 清洗
# ---------------------------------------------------------------------------
JS_EXTRACT_DETAIL = """
(() => {
    const info = {};
    // Title and salary
    info.title = document.querySelector('.info-primary .name h1')?.textContent?.trim()
        || document.querySelector('.name h1')?.textContent?.trim()
        || document.title.split('-')[0]?.trim();
    info.salary = document.querySelector('.info-primary .salary')?.textContent?.trim()
        || document.querySelector('.salary')?.textContent?.trim() || '';

    // Tags (experience, education, etc)
    const tagItems = document.querySelectorAll('.info-primary .tag-list span');
    const tagTexts = Array.from(tagItems).map(t => t.textContent.trim());
    info.experience = tagTexts[0] || '';
    info.education = tagTexts[1] || '';

    // JD
    info.jd = document.querySelector('.job-sec-text')?.textContent?.trim() || '';

    // Company info - try multiple selectors
    const companyLinks = document.querySelectorAll('.sider-company .company-info a');
    info.company = '';
    for (const link of companyLinks) {
        const text = link.textContent.trim();
        if (text && text.length > 0 && !text.includes('http')) {
            info.company = text;
            break;
        }
    }
    if (!info.company) {
        // Fallback: extract from page title "「职位」_公司名招聘"
        const titleMatch = document.title.match(/_(.+?)招聘/);
        info.company = titleMatch ? titleMatch[1] : '';
    }

    // Company details
    const companyTags = document.querySelectorAll('.sider-company .res-industry-item, .company-info-item');
    info.company_size = '';
    info.company_industry = '';
    companyTags.forEach(tag => {
        const text = tag.textContent.trim();
        if (text.includes('人')) info.company_size = text;
        else if (!info.company_industry) info.company_industry = text;
    });

    // HR info（经实测适配：人名在 .job-boss-info .name；职位在 .boss-info-attr「公司名·职位」）
    const bossSection = document.querySelector('.job-boss-info') || document.querySelector('.boss-info-attr');
    info.hr_name = '';
    info.hr_title = '';
    if (bossSection) {
        const nameEl = bossSection.querySelector('.name');
        if (nameEl && nameEl.textContent.trim()) {
            info.hr_name = nameEl.textContent.trim();
        }
    }
    // 职位：.boss-info-attr 文本「公司名·职位」取 · 后段
    const attrEl = document.querySelector('.boss-info-attr');
    if (attrEl) {
        const raw = attrEl.textContent.trim().replace(/\\s+/g, '');
        const parts = raw.split('·');
        if (parts.length >= 2) {
            if (!info.hr_name) info.hr_name = parts[parts.length - 2] || '';
            info.hr_title = parts[parts.length - 1] || '';
        } else if (!info.hr_name) {
            info.hr_name = raw;
        }
    }
    info.hr_active = document.querySelector('.boss-active-time')?.textContent?.trim() || '';

    // URL
    info.url = window.location.pathname;

    return JSON.stringify(info);
})()
"""


def extract_detail(target_id):
    """提取详情页完整信息，薪资 iconfont 自动清洗。"""
    val = eval_js_json(target_id, JS_EXTRACT_DETAIL)
    info = val if isinstance(val, dict) else {}
    info["salary"] = clean_salary(info.get("salary", ""))
    return info


# ---------------------------------------------------------------------------
# zhipin 薪资 iconfont 清洗映射（详情页交叉验证钉死）
# 平台用私有区字符 U+E031~U+E03A 表示 0-9，页面直接读是乱码（如 "‐K·薪"）。
# 映射表（10 条详情页交叉验证）：
#   U+E031=0  U+E032=1  U+E033=2  U+E034=3  U+E035=4  U+E036=5
#   U+E037=6  U+E038=7  U+E039=8  U+E03A=9
# ---------------------------------------------------------------------------
_SALARY_ICONFONT_MAP = {
    0xE031: "0", 0xE032: "1", 0xE033: "2", 0xE034: "3", 0xE035: "4",
    0xE036: "5", 0xE037: "6", 0xE038: "7", 0xE039: "8", 0xE03A: "9",
}


def clean_salary(raw):
    """把 zhipin 薪资 iconfont 乱码清洗为可读文本。
    '\\uE039-\\uE032\\uE031K·\\uE032\\uE039薪' -> '8-10K·18薪'。
    非私有区字符（- K 元/天 薪 等）原样保留。
    """
    if not raw:
        return ""
    out = []
    for ch in raw:
        cp = ord(ch)
        if cp in _SALARY_ICONFONT_MAP:
            out.append(_SALARY_ICONFONT_MAP[cp])
        else:
            out.append(ch)
    return "".join(out)


def extract_cards(target_id):
    """提取当前页岗位卡片列表，薪资 iconfont 自动清洗。"""
    val = eval_js_json(target_id, JS_EXTRACT_CARDS)
    cards = val if isinstance(val, list) else []
    for c in cards:
        c["salary"] = clean_salary(c.get("salary", ""))
    return cards


def page_ok(target_id):
    """页面是否正常渲染（非白屏 39 字节）。"""
    val = eval_js(target_id, JS_PAGE_LEN)
    try:
        return int(val) > 500
    except (TypeError, ValueError):
        return False
