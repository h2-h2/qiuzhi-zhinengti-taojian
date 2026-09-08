# scrape_zhipin_cdp.py：Boss直聘专用采集（CDP 代理通道，绕风控白屏）
# -*- coding: utf-8 -*-
"""
scrape_zhipin_cdp.py - Boss直聘专用采集（CDP 代理通道，绕风控白屏）

用法（工作目录 skills/岗位猎手/）：
  python scripts/scrape_zhipin_cdp.py -k 后端开发 -c 广州 -g 实习 [--pages 2] [--dry]
  python scripts/scrape_zhipin_cdp.py -k 前端 -c 广州 -g 校招

流程：
  1. 确保 CDP 代理（node scripts/runtime/cdp-proxy.mjs）已启动并连上 Chrome(9222)
  2. 新开标签导航到 zhipin 首页 → 校验非白屏
  3. 方案 B 真人式模拟搜索：点搜索框 → 逐字输入 → 回车（复用 scraper.search_by_keyboard 思路）
  4. 页面内 JS 提取 li.job-card-box → 分页翻页
  5. 入库 jobs.db（与 collect.py scrape 相同 schema）
"""
import argparse
import json
import os
import sys
import time

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL_ROOT, "scripts"))

import cdp_client  # noqa: E402
from db import get_db, insert_job  # noqa: E402

CITY_CODES = {
    "北京": "101010100", "上海": "101020100", "广州": "101280100", "深圳": "101280600",
    "杭州": "101210100", "成都": "101270100", "武汉": "101200100", "西安": "101110100",
    "南京": "101190100", "苏州": "101190400", "天津": "101030100", "重庆": "101040100",
}
SEARCH_URL = "https://www.zhipin.com/web/geek/jobs?query={kw}&city={city}"

# 真人式模拟搜索：回首页 → 点搜索框 → 逐字输入 → 回车
JS_CLICK_SEARCH_BOX = """
(() => {
    const sel = document.querySelector('.search-form input, .search-box input, input[placeholder*="搜索"], .ipt-search, input.search');
    if (sel) { sel.click(); return sel.placeholder || 'search-input'; }
    return '';
})()
"""
JS_TYPE_AND_ENTER = """
(() => {
    const inp = document.activeElement || document.querySelector('.search-form input, .search-box input');
    return inp ? (inp.tagName + '|' + (inp.className || '')) : '';
})()
"""
JS_PRESS_ENTER = """
(() => {
    const inp = document.activeElement;
    if (inp) {
        inp.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', code:'Enter', keyCode:13, which:13, bubbles:true}));
        inp.dispatchEvent(new KeyboardEvent('keyup', {key:'Enter', code:'Enter', keyCode:13, which:13, bubbles:true}));
    }
    return true;
})()
"""


def human_type(target_id, text, cdp):
    """逐字输入（80-150ms/字），模拟真人。"""
    ok = cdp.click(target_id, "input.ipt-search, .search-form input, .search-box input") or True
    for ch in text:
        cdp.eval_js(target_id, f"(() => {{ const inp = document.activeElement || document.querySelector('input.ipt-search, .search-form input, .search-box input'); if (inp) {{ inp.value += {json.dumps(ch)}; inp.dispatchEvent(new Event('input', {{bubbles:true}})); }} return true; }})()")
        time.sleep(0.08 + (0.07 if ch.isalpha() else 0.03))


def main():
    ap = argparse.ArgumentParser(description="Boss直聘专用采集（CDP 代理通道）")
    ap.add_argument("-k", "--keyword", required=True)
    ap.add_argument("-c", "--city", default="广州")
    ap.add_argument("-g", "--group", default="实习", choices=["实习", "校招", "社招"])
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--dry", action="store_true", help="只验证页面可采，不入库")
    args = ap.parse_args()

    # 1) CDP 代理就绪
    health, err = cdp_client.ensure_proxy()
    if err:
        print(json.dumps({"error": err}, ensure_ascii=False)); sys.exit(1)
    print(f"[OK] CDP 代理已连接: {health.get('browserProduct', '?')} port={health.get('chromePort')} portGuard={health.get('portGuard')}", flush=True)

    cdp = cdp_client

    # 2) 新开标签 → 首页
    tid = cdp.new_tab("https://www.zhipin.com/")
    if not tid:
        print(json.dumps({"error": "新开标签失败"}, ensure_ascii=False)); sys.exit(1)
    time.sleep(8)
    if not cdp.page_ok(tid):
        print(json.dumps({"error": f"zhipin 首页白屏（HTML 异常小）。URL={cdp.info_page(tid)}"}, ensure_ascii=False)); sys.exit(1)
    print(f"[OK] 首页渲染正常（非白屏）", flush=True)

    # 3) 搜索页导航（复数 URL /web/geek/jobs —— 单数 /job 会触发登录墙 /web/user/）
    city_code = CITY_CODES.get(args.city, "101280100")
    search_url = SEARCH_URL.format(kw=args.keyword, city=city_code)
    print(f"[INFO] 导航搜索页: {search_url}", flush=True)
    cdp.navigate(tid, search_url, wait_ready=True, timeout=30)

    # 轮询等待卡片出现（zhipin 有 _security_check 重定向，需等页面稳定）
    cards = []
    for _ in range(15):
        time.sleep(2)
        if not cdp.page_ok(tid):
            continue
        cards = cdp.extract_cards(tid)
        if cards:
            print(f"[OK] 方案A 搜索页已出卡片: {len(cards)} 条", flush=True)
            break
    else:
        cards = []

    # 4) 分页采集（首页卡片已在上面提取）
    all_cards = list(cards)
    if args.pages > 1:
        for page_no in range(2, args.pages + 1):
            # 滚动到底触发加载/翻页
            cdp.scroll(tid, y=6000)
            time.sleep(2)
            cdp.scroll(tid, y=12000)
            time.sleep(2)
            # 点下一页按钮
            clicked = cdp.eval_js(tid, """
(() => {
    const btn = document.querySelector('.ui-pager a.next, a.ui-pager-next, .pager-next');
    if (btn) { btn.click(); return true; }
    return false;
})()
""")
            if not clicked:
                break
            # 等待新页卡片
            new_cards = []
            for _ in range(10):
                time.sleep(2)
                new_cards = cdp.extract_cards(tid)
                if new_cards:
                    break
            print(f"  页 {page_no}: 提取 {len(new_cards)} 条", flush=True)
            all_cards.extend(new_cards)

    # 去重
    seen, uniq = set(), []
    for c in all_cards:
        key = c.get("url", "")
        if key and key not in seen:
            seen.add(key)
            uniq.append(c)

    print(f"\n[RESULT] 共采集 {len(all_cards)} 条（去重后 {len(uniq)} 条）")

    if args.dry:
        for c in uniq[:8]:
            print(f"  {c['title']} | {c['salary']} | {c['company']} | {c['location']}")
        sys.exit(0)

    # 5) 入库（与 collect.py scrape 一致 schema）
    db = get_db()
    inserted = 0
    for c in uniq:
        job = {
            "title": c.get("title", ""),
            "company": c.get("company", "") or c.get("boss", ""),
            "salary": c.get("salary", ""),
            "city": c.get("location", ""),
            "group": args.group,
            "source": "zhipin",
            "url": "https://www.zhipin.com" + c.get("url", ""),
            "published_at": time.strftime("%Y-%m-%d"),
        }
        if insert_job(db, job) == "inserted":
            inserted += 1
    db.close()
    print(json.dumps({"ok": True, "platform": "zhipin", "keyword": args.keyword,
                      "group": args.group, "collected": len(all_cards),
                      "inserted": inserted, "exists": len(uniq) - inserted}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
