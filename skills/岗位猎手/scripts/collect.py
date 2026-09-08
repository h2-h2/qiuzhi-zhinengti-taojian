# collect.py：岗位猎手 CLI（job-hunter）
# -*- coding: utf-8 -*-
"""
collect.py - 岗位猎手 CLI（job-hunter）

命令：
  python collect.py scrape    -p all|yuejiuye|ncss24365|zhipin -k 关键词 -c 城市 -g 校招|实习|社招 [--attach] [--min-jobs 20]
  python collect.py prefilter [-g 组]
  python collect.py score     [--threshold 71] [--max 20]
  python collect.py confirm
  python collect.py export    [-o delivery_list.json] [-f json|md|csv]
  python collect.py gap       [--threshold 71] [--max 20] [-o data/resume_gap_report.md]   # 简历缺口分析（给简历写手）
  python collect.py selftest

说明：
  - scrape 单平台采集软目标默认 20 条（config search.min_jobs，--min-jobs 可覆盖，理想三平台共 60 条）：
    达到即停止翻页；全部翻完仍未达 20 条（平台数据有限/风控拦截）时如实说明实际数量、正常结束，
    不视为失败、不伪造数据；如需更多可加大 --pages / 换关键词 / -p all 多平台合并。
  - gap：对 status=approved 且 match_score>=threshold 的岗位，对照 JD 硬性要求分析简历缺口，
    产出 data/resume_gap_report.md，供「简历写手」按缺口补全简历。

输出：成功/失败均 JSON。投递/打招呼一律默认 dry-run，绝不自动投递。
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common            # noqa: E402
import db                # noqa: E402
import export            # noqa: E402
import prefilter         # noqa: E402
import scraper           # noqa: E402
import scorer            # noqa: E402
import confirm           # noqa: E402

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLATFORMS_DIR = os.path.join(SKILL_ROOT, "platforms")


def load_config():
    path = os.path.join(SKILL_ROOT, "assets", "config.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def load_platforms(filter_names=None):
    out = {}
    if not os.path.isdir(PLATFORMS_DIR):
        return out
    for fn in sorted(os.listdir(PLATFORMS_DIR)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(PLATFORMS_DIR, fn), encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except Exception as e:
            print(json.dumps({"error": f"平台配置 {fn} 解析失败: {e}"}, ensure_ascii=False))
            sys.exit(1)
        if filter_names and cfg.get("platform") not in filter_names:
            continue
        out[cfg.get("platform")] = cfg
    return out


def cmd_scrape(args):
    config = load_config()
    # 【采集软目标】单平台默认 20 条（config search.min_jobs），达到即停止翻页；全部翻完未达则如实说明实际数量、正常结束
    min_jobs = args.min_jobs or config.get("search", {}).get("min_jobs", 20)
    # 【zhipin 专用通道】经实测：Playwright 直连被 Boss直聘风控白屏拦截，
    # 改用 Node CDP 代理（scripts/runtime/cdp-proxy.mjs + cdp_client.py）可正常采集。
    if args.platform == "zhipin":
        _scrape_zhipin_cdp(args, min_jobs)
        return

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
        sys.exit(1)

    cfgs = load_platforms(None if args.platform == "all" else [args.platform])
    if not cfgs:
        print(json.dumps({"error": f"未知平台: {args.platform}"}, ensure_ascii=False))
        sys.exit(1)

    # 【自动检测等待窗口】先探测共享调试端口；用户还没打开浏览器时进入轮询等待，
    # 检测到端口自动继续，不让用户"干等"（超时由 wait_for_port 提示并返回 False）。
    port = args.port or common.get_shared_debug_port() or scraper.DEFAULT_PORT
    first_cfg = next(iter(cfgs.values()))
    launch_url = first_cfg.get("login_url") or first_cfg.get("url") or ""
    # 阶段1：给用户 ~15 秒自己打开调试浏览器（高级用户/已打开的情况直接通过）
    if not scraper.wait_for_port(port, first_cfg, timeout=15):
        # 阶段2：自动启动真实浏览器（subprocess 启动系统 Edge/Chrome，非 Playwright launch，
        # 无自动化特征，Boss直聘反爬检测不出；用户仅需在弹出窗口扫码/手动登录）
        ok, msg = scraper.launch_real_browser(port, url=launch_url)
        if ok:
            print(f"[AUTO] 已自动为您打开浏览器窗口（{msg}）。", flush=True)
            print("[AUTO] 请在弹出的窗口中手动登录（工具绝不代填密码/验证码），登录后自动继续…", flush=True)
        else:
            print(f"[AUTO] 自动打开浏览器失败：{msg}", flush=True)
            print(scraper.reminder_message(first_cfg), flush=True)
        # 阶段3：继续等待剩余时间
        remain = max(args.wait_timeout - 15, 0)
        if not scraper.wait_for_port(port, first_cfg, timeout=remain):
            print(json.dumps({
                "error": "未检测到调试浏览器。请以 --remote-debugging-port=9222 --remote-allow-origins=* 打开浏览器并登录后重试。",
                "hint": scraper.reminder_message(first_cfg),
            }, ensure_ascii=False))
            sys.exit(1)

    db_conn = db.get_db()
    inserted = existed = 0
    per_platform = {}
    with sync_playwright() as p:
        for plat, cfg in cfgs.items():
            # 【禁止脚本拉起浏览器】一律附着用户亲手打开的调试浏览器；未发现时输出提醒消息
            try:
                browser, is_attach, used_port = scraper.resolve_browser(p, cfg, attach=args.attach, port=args.port)
            except Exception as e:
                print(json.dumps({"error": f"{plat} 浏览器不可用: {e}"}, ensure_ascii=False))
                continue
            try:
                page = scraper.pick_dedicated_page(browser, cfg.get("domain", ""))
                # 附着模式：就地导航到登录入口（不劫持用户页；空白页就地 goto，其余新开专属页）
                domain = cfg.get("domain", "")
                cur = page.url or ""
                if domain not in cur:
                    entry = cfg.get("login_url") or cfg.get("url", "")
                    if cur in ("about:blank", "", "chrome-error://chromewebdata/"):
                        page.goto(entry, timeout=30000, wait_until="domcontentloaded")
                    else:
                        page = scraper.pick_dedicated_page(browser, "")
                        page.goto(entry, timeout=30000, wait_until="domcontentloaded")

                nick = scraper.ensure_login(page, cfg)
                if nick is None:
                    continue
                items = scraper.scrape_platform(page, cfg, args.keyword, args.city, args.group, limit=args.pages, min_jobs=min_jobs)
                local_i = local_e = 0
                for it in items:
                    if "jd" not in it:
                        it = scraper.enrich_detail(page, it, cfg)
                    res = db.insert_job(db_conn, it)
                    if res == "inserted":
                        local_i += 1
                    else:
                        local_e += 1
                per_platform[plat] = {"collected": len(items), "inserted": local_i, "exists": local_e}
                inserted += local_i
                existed += local_e
            finally:
                # 附着模式不关闭浏览器（保留用户登录态）
                pass
    db_conn.close()
    out = {
        "ok": True, "platforms": per_platform, "inserted": inserted, "exists": existed,
        "group": args.group, "keyword": args.keyword,
    }
    total_collected = sum(v["collected"] for v in per_platform.values())
    if total_collected < min_jobs:
        out["note"] = (f"本次共采集 {total_collected} 条（单平台软目标 {min_jobs} 条，理想三平台合计 60 条）。"
                       f"该平台/关键词实际可采数量即为此数，属正常，不视为失败、不伪造数据。"
                       f"如需更多可加大 --pages、更换关键词，或用 -p all 多平台合并。")
    print(json.dumps(out, ensure_ascii=False, indent=2))


def _port_open(port, timeout=2):
    """探测 CDP 调试端口是否就绪。"""
    import socket as _socket
    try:
        with _socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def _scrape_zhipin_cdp(args, min_jobs=None):
    """Boss直聘专用采集：Node CDP 代理通道（绕风控白屏）。

    复用了 scrape_zhipin_cdp.py 的实测参数：
      - 搜索 URL 用复数 /web/geek/jobs?query=&city=（单数 /job 触发登录墙）
      - 卡片提取 li.job-card-box / .job-name(href) / .boss-name(公司) / .company-location
      - 依赖 Node.js 22+（runtime/cdp-proxy.mjs 内置 WebSocket）
    """
    import importlib
    try:
        cdp = importlib.import_module("cdp_client")
    except ImportError:
        print(json.dumps({"error": "缺少 cdp_client.py（zhipin CDP 通道）"}, ensure_ascii=False))
        sys.exit(1)

    # 【浏览器就绪确保】zhipin 专用通道与通用路径一致：调试端口未就绪时自动启动
    # 真实浏览器（独立配置目录，无自动化特征；用户仅需在弹出的窗口扫码/手动登录，绝不代填）。
    port = args.port or common.get_shared_debug_port() or scraper.DEFAULT_PORT
    if not _port_open(port):
        print("[AUTO] 未检测到调试浏览器，正在启动真实浏览器窗口（独立配置目录，不影响您正在使用的浏览器）…", flush=True)
        launch_url = "https://www.zhipin.com/"
        ok, msg = scraper.launch_real_browser(port, url=launch_url)
        if not ok:
            print(json.dumps({
                "error": f"自动打开浏览器失败: {msg}",
                "hint": "请手动以 --remote-debugging-port=9222 --remote-allow-origins=* 打开浏览器并登录 Boss直聘 后重试；或双击「一键打开调试浏览器.bat」。",
            }, ensure_ascii=False))
            sys.exit(1)
        print(f"[AUTO] 浏览器已启动（{msg}），请在弹出的窗口扫码/手动登录 Boss直聘，登录后自动继续（最多等待 {args.wait_timeout} 秒）…", flush=True)
        if not scraper.wait_for_port(port, {"url": launch_url, "login_url": launch_url}, timeout=args.wait_timeout):
            print(json.dumps({
                "error": "等待浏览器登录超时",
                "hint": "请打开浏览器并扫码/手动登录 Boss直聘 后重试。",
            }, ensure_ascii=False))
            sys.exit(1)

    city_code_map = {
        "北京": "101010100", "上海": "101020100", "广州": "101280100", "深圳": "101280600",
        "杭州": "101210100", "成都": "101270100", "武汉": "101200100", "西安": "101110100",
        "南京": "101190100", "苏州": "101190400", "天津": "101030100", "重庆": "101040100",
    }
    city_code = city_code_map.get(args.city, "101280100")
    search_url = f"https://www.zhipin.com/web/geek/jobs?query={args.keyword}&city={city_code}"

    health, err = cdp.ensure_proxy()
    if err:
        print(json.dumps({"error": err}, ensure_ascii=False))
        sys.exit(1)
    print(f"[OK] CDP 代理已连接: {health.get('browserProduct', '?')} port={health.get('chromePort')} portGuard={health.get('portGuard')}", flush=True)

    tid = cdp.new_tab("https://www.zhipin.com/")
    if not tid:
        print(json.dumps({"error": "新开标签失败（CDP 代理未能连接浏览器）", "hint": "请确认浏览器已以 --remote-debugging-port=9222 打开且已登录 Boss直聘；若此前运行过采集可能存在残留代理进程（端口3456），关闭后重试。"}, ensure_ascii=False))
        sys.exit(1)
    import time as _t
    _t.sleep(8)
    if not cdp.page_ok(tid):
        print(json.dumps({"error": "zhipin 首页白屏，CDP 通道不可用。请确认浏览器已用 --remote-debugging-port=9222 打开且已登录。"}, ensure_ascii=False))
        sys.exit(1)
    print("[OK] 首页渲染正常（非白屏）", flush=True)

    print(f"[INFO] 导航搜索页: {search_url}", flush=True)
    cdp.navigate(tid, search_url, wait_ready=True, timeout=30)

    # 轮询等待卡片（zhipin 有 _security_check 重定向，需等页面稳定）
    cards = []
    for _ in range(15):
        _t.sleep(2)
        if not cdp.page_ok(tid):
            continue
        cards = cdp.extract_cards(tid)
        if cards:
            print(f"[OK] 搜索页已出卡片: {len(cards)} 条", flush=True)
            break

    # 分页（滚动 + 下一页按钮）
    all_cards = list(cards)
    if args.pages > 1:
        for page_no in range(2, args.pages + 1):
            if min_jobs and len(all_cards) >= min_jobs:
                print(f"[INFO] 已采 {len(all_cards)} 条，达到目标 {min_jobs} 条，停止翻页。", flush=True)
                break
            cdp.scroll(tid, y=6000); _t.sleep(2)
            cdp.scroll(tid, y=12000); _t.sleep(2)
            clicked = cdp.eval_js(tid, """(() => {
                const btn = document.querySelector('.ui-pager a.next, a.ui-pager-next, .pager-next');
                if (btn) { btn.click(); return true; }
                return false;
            })()""")
            if not clicked:
                break
            new_cards = []
            for _ in range(10):
                _t.sleep(2)
                new_cards = cdp.extract_cards(tid)
                if new_cards:
                    break
            print(f"  页 {page_no}: {len(new_cards)} 条", flush=True)
            all_cards.extend(new_cards)

    # 去重
    seen, uniq = set(), []
    for c in all_cards:
        key = c.get("url", "")
        if key and key not in seen:
            seen.add(key)
            uniq.append(c)

    # 详情页 enrichment（--enrich-detail 时，登录态下补齐 JD/HR/公司信息）
    if getattr(args, "enrich_detail", False) and uniq:
        print(f"[INFO] 打开详情页补齐信息（上限 {args.enrich_limit} 条，每条约 8-10s）…", flush=True)
        enriched = 0
        for c in uniq[:args.enrich_limit]:
            if not c.get("url"):
                continue
            detail_url = "https://www.zhipin.com" + c.get("url", "")
            try:
                cdp.navigate(tid, detail_url, wait_ready=True, timeout=30)
                for _ in range(8):  # 轮询等详情渲染
                    _t.sleep(2)
                    detail = cdp.extract_detail(tid)
                    if detail.get("jd") or detail.get("company"):
                        break
                if detail.get("jd"):
                    c["jd"] = detail.get("jd", "")
                    c["hr_name"] = detail.get("hr_name", "")
                    c["hr_title"] = detail.get("hr_title", "")
                    c["company_size"] = detail.get("company_size", "")
                    c["company_industry"] = detail.get("company_industry", "")
                    if detail.get("salary"):
                        c["salary"] = detail.get("salary", c.get("salary", ""))
                    if detail.get("company"):
                        c["company"] = detail.get("company", c.get("company", ""))
                    enriched += 1
            except Exception as e:
                print(f"  [WARN] 详情页 {detail_url[:60]} 失败: {str(e)[:60]}", flush=True)
        print(f"[INFO] 详情页补充完成: {enriched}/{min(len(uniq), args.enrich_limit)} 条", flush=True)

    # 入库
    db_conn = db.get_db()
    inserted = existed = 0
    for c in uniq:
        job = {
            "title": c.get("title", ""),
            "company": c.get("company", "") or c.get("boss", ""),
            "salary": c.get("salary", ""),
            "city": c.get("location", ""),
            "experience": c.get("experience", ""),
            "education": c.get("education", ""),
            "jd": c.get("jd", ""),
            "hr_name": c.get("hr_name", ""),
            "hr_title": c.get("hr_title", ""),
            "hr_active": 1 if c.get("hr_active") else 0,
            "company_size": c.get("company_size", ""),
            "company_industry": c.get("company_industry", ""),
            "group": args.group,
            "source": "zhipin",
            "url": "https://www.zhipin.com" + c.get("url", ""),
            "published_at": time.strftime("%Y-%m-%d"),
        }
        if db.insert_job(db_conn, job) == "inserted":
            inserted += 1
        else:
            existed += 1
    db_conn.close()

    out = {
        "ok": True,
        "platforms": {"zhipin": {"collected": len(all_cards), "inserted": inserted, "exists": existed}},
        "inserted": inserted, "exists": existed,
        "group": args.group, "keyword": args.keyword,
    }
    if min_jobs and len(all_cards) < min_jobs:
        out["note"] = (f"本次共采集 {len(all_cards)} 条（单平台软目标 {min_jobs} 条）。"
                       f"该平台/关键词实际可采数量即为此数，属正常，不视为失败、不伪造数据。"
                       f"如需更多可加大 --pages、更换关键词。")
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_prefilter(args):
    config = load_config()
    db_conn = db.get_db()
    jobs = db.get_jobs(db_conn, status="pending")
    passed = rejected = deferred = 0
    for j in jobs:
        qs, reason = prefilter.quick_score(j, config, args.group or j.get("grp", "校招"))
        if qs == 0:
            if prefilter.is_group_mismatch(reason):
                # 组反转（如实习组里的校招/社招岗）：不丢弃，单独列出到清单末尾
                db.update_score(db_conn, j["id"], 0, reason, quick_score=0)
                db.update_status(db_conn, j["id"], "deferred", f"非本组岗位: {reason}")
                deferred += 1
            else:
                db.update_score(db_conn, j["id"], 0, reason, quick_score=0)
                db.update_status(db_conn, j["id"], "filtered", f"预筛拒绝: {reason}")
                rejected += 1
        else:
            db.update_score(db_conn, j["id"], j.get("score", 0), j.get("score_reason", ""), quick_score=100)
            passed += 1
    db_conn.close()
    print(json.dumps({"ok": True, "group": args.group or "按岗位原组", "passed": passed, "rejected": rejected, "deferred": deferred}, ensure_ascii=False))


def cmd_score(args):
    config = load_config()
    db_conn = db.get_db()
    resume = None
    resume_path = config.get("profile", {}).get("resume_path", "")
    if args.resume:
        resume = open(args.resume, encoding="utf-8").read()
    scored, filtered, failed, errors = scorer.score_jobs(config, db_conn, threshold=args.threshold, max_candidates=args.max, resume_text=resume)
    db_conn.close()
    out = {"ok": True, "scored": scored, "filtered": filtered, "failed": failed}
    if errors:
        out["errors"] = errors[:10]
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_confirm(args):
    db_conn = db.get_db()
    confirm.confirm_jobs(db_conn, load_config())
    db_conn.close()


def cmd_export(args):
    db_conn = db.get_db()
    export.export_from_db(db_conn, args.output, fmt=args.format)
    db_conn.close()
    print(json.dumps({"ok": True, "path": args.output, "format": args.format}, ensure_ascii=False))


def cmd_gap(args):
    """简历缺口分析：对照岗位 JD 硬性要求，输出简历还缺什么才符合招聘条件（供「简历写手」补全）。

    分析对象：status=approved 且 match_score >= threshold 的岗位（即已确认要投递的岗位）。
    产出：data/resume_gap_report.md —— 每个岗位的缺口清单 + 高频缺口汇总。
    """
    config = load_config()
    db_conn = db.get_db()
    resume = None
    if args.resume:
        with open(args.resume, encoding="utf-8") as f:
            resume = f.read()
    results, errors = scorer.analyze_gaps(config, db_conn, threshold=args.threshold, max_candidates=args.max, resume_text=resume)
    out_path = args.output
    summary = scorer.write_gap_report(results, out_path) if results else []
    db_conn.close()
    out = {"ok": True, "analyzed": len(results), "report": out_path}
    if errors:
        out["errors"] = errors[:10]
    if summary:
        out["top_gaps"] = summary
    if not results and not errors:
        out["note"] = "没有可分析的已确认岗位（先 scrape → prefilter → score → confirm 产生 approved 岗位，再跑 gap）。"
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_selftest(args):
    """无需浏览器/中台：预筛规则 + 排序规则 + 去重键 + 状态机自检。"""
    results = []

    # 1) 预筛：实习组反转
    cfg = {"profile": {"deal_breakers": ["外包"]}}
    intern_job = {"title": "AI算法实习生", "company": "腾讯", "salary": "8-12K", "url": "http://x/job_detail/1"}
    full_job = {"title": "AI工程师", "company": "腾讯", "salary": "20-30K", "url": "http://x/job_detail/2"}
    anon_job = {"title": "AI工程师", "company": "某知名公司", "salary": "20-30K", "url": "http://x/job_detail/3"}
    results.append(("prefilter_intern_group_keep", prefilter.quick_score(intern_job, cfg, "实习")[0] == 100))
    results.append(("prefilter_nonintern_reject", prefilter.quick_score(full_job, cfg, "实习")[0] == 0))
    results.append(("prefilter_intern_reject_full", prefilter.quick_score(intern_job, cfg, "校招")[0] == 0))
    results.append(("prefilter_anon_reject", prefilter.quick_score(anon_job, cfg, "校招")[0] == 0))
    results.append(("prefilter_dealbreaker", prefilter.quick_score({"title": "XX外包工程师", "company": "A公司", "salary": "20K", "url": "u"}, cfg, "校招")[0] == 0))
    # 组反转识别：非实习岗在实习组是"组不匹配"(deferred)，不是硬伤(filtered)
    _q, _r1 = prefilter.quick_score(full_job, cfg, "实习")
    _q, _r2 = prefilter.quick_score(intern_job, cfg, "校招")
    results.append(("prefilter_grp_mismatch_detect", prefilter.is_group_mismatch(_r1) and prefilter.is_group_mismatch(_r2)))
    results.append(("prefilter_anon_not_grp_mismatch", not prefilter.is_group_mismatch("匿名公司岗位")))

    # 2) 排序：校招->实习->社招；组内平台序；同组同平台匹配度降序；全局连续编号
    sample = [
        {"group": "实习", "source": "ncss24365", "match_score": 92, "published_at": "[发布日期]", "title": "Java后端实习", "url": "u1"},
        {"group": "校招", "source": "zhipin", "match_score": 95, "published_at": "[发布日期]", "title": "算法工程师校招", "url": "u2"},
        {"group": "社招", "source": "zhipin", "match_score": 70, "published_at": "[发布日期]", "title": "数据分析社招", "url": "u3"},
        {"group": "实习", "source": "yuejiuye", "match_score": 88, "published_at": "[发布日期]", "title": "前端开发实习生", "url": "u4"},
        {"group": "校招", "source": "ncss24365", "match_score": 83, "published_at": "[发布日期]", "title": "后端开发校招", "url": "u5"},
        {"group": "社招", "source": "yuejiuye", "match_score": 64, "published_at": "[发布日期]", "title": "市场专员社招", "url": "u6"},
        {"group": "实习", "source": "yuejiuye", "match_score": 81, "published_at": "[发布日期]", "title": "测试开发实习", "url": "u7"},
        {"group": "校招", "source": "yuejiuye", "match_score": 76, "published_at": "[发布日期]", "title": "产品运营校招", "url": "u8"},
        {"group": "实习", "source": "zhipin", "match_score": 79, "published_at": "[发布日期]", "title": "UI设计实习", "url": "u9"},
        # deferred（非本组岗位）：必须排到末尾，且导出分组为「非本组(参考)」
        {"group": "校招", "source": "yuejiuye", "match_score": 95, "published_at": "[发布日期]", "title": "校招岗被推迟", "url": "u10", "status": "deferred"},
    ]
    ordered = export._ordered(sample)
    got = [(r["group"], r["source"]) for r in ordered]
    expected = [
        ("校招", "yuejiuye"), ("校招", "ncss24365"), ("校招", "zhipin"),
        ("实习", "yuejiuye"), ("实习", "yuejiuye"), ("实习", "ncss24365"), ("实习", "zhipin"),
        ("社招", "yuejiuye"), ("社招", "zhipin"),
        ("校招", "yuejiuye"),  # deferred 原组，但应排最后
    ]
    results.append(("sort_grp_src", got == expected))
    # deferred 岗位导出时分组显示为「非本组(参考)」
    exported = export.export_list(ordered, os.path.join(SKILL_ROOT, "data", "selftest_delivery.json"), fmt="json")["items"]
    last_item = exported[-1]
    results.append(("deferred_group_last", last_item["group"] == "非本组(参考)" and last_item["title"] == "校招岗被推迟"))
    # 同组同平台匹配度降序 + 全局连续编号
    internship_yj = [r for r in ordered if r["group"] == "实习" and r["source"] == "yuejiuye"]
    results.append(("sort_match_desc", [r["match_score"] for r in internship_yj] == [88, 81]))
    nos = [r["no"] for r in export.export_list(ordered, os.path.join(SKILL_ROOT, "data", "selftest_delivery.json"), fmt="json")["items"]]
    results.append(("global_numbering", nos == list(range(1, 11))))

    # 3) 去重键
    results.append(("job_id_from_url", db.job_id_from_url("https://x.com/job_detail/abc123?x=1") == "abc123"))

    # 4) 状态机初始值
    db_conn = db.get_db()
    jid = db.job_id_from_url("http://selftest/job_detail/s1")
    db_conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
    db_conn.commit()
    db.insert_job(db_conn, {"title": "selftest", "url": "http://selftest/job_detail/s1", "source": "yuejiuye", "group": "实习"})
    db.insert_job(db_conn, {"title": "selftest", "url": "http://selftest/job_detail/s1", "source": "yuejiuye", "group": "实习"})
    n = db_conn.execute("SELECT COUNT(*) c FROM jobs WHERE id=?", (jid,)).fetchone()["c"]
    db_conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
    db_conn.commit()
    db_conn.close()
    results.append(("dedup_insert_or_ignore", n == 1))

    ok = all(flag for _, flag in results)
    for name, flag in results:
        print(f"  [{'PASS' if flag else 'FAIL'}] {name}")
    print(json.dumps({"selftest": "PASS" if ok else "FAIL", "checks": len(results)}, ensure_ascii=False))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description="岗位猎手 - 三平台采集/评分/人工确认/导出")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scrape")
    s.add_argument("-p", "--platform", required=True)
    s.add_argument("-k", "--keyword", required=True)
    s.add_argument("-c", "--city", default="")
    s.add_argument("-g", "--group", default="实习", choices=["实习", "校招", "社招"])
    s.add_argument("--attach", action="store_true", help="附着已调试浏览器（绕过 SSO 自动登录回调）")
    s.add_argument("--port", type=int, default=0, help="CDP 端口（attach 时）")
    s.add_argument("--pages", type=int, default=3, help="最大翻页数（硬顶 10）")
    s.add_argument("--min-jobs", type=int, default=0, help="单平台采集软目标（默认取 config search.min_jobs=20，理想三平台共 60 条）；达到即停翻页，全部翻完未达则如实说明实际数量、正常结束")
    s.add_argument("--wait-timeout", type=int, default=300, help="等待用户打开浏览器的轮询窗口秒数（默认 300）")
    s.add_argument("--enrich-detail", action="store_true", help="zhipin:采集后打开详情页补齐 JD/HR/公司信息（慢，每条 ~10s）")
    s.add_argument("--enrich-limit", type=int, default=10, help="zhipin:详情页补充条数上限（默认 10）")
    s.set_defaults(func=cmd_scrape)

    pf = sub.add_parser("prefilter")
    pf.add_argument("-g", "--group", choices=["实习", "校招", "社招"], help="按组预筛（默认按岗位原组）")
    pf.set_defaults(func=cmd_prefilter)

    sc = sub.add_parser("score")
    sc.add_argument("--threshold", type=int, default=None)
    sc.add_argument("--max", type=int, default=None)
    sc.add_argument("--resume", default="", help="简历路径（覆盖配置 profile.resume_path）")
    sc.set_defaults(func=cmd_score)

    cf = sub.add_parser("confirm")
    cf.set_defaults(func=cmd_confirm)

    ex = sub.add_parser("export")
    ex.add_argument("-o", "--output", default="delivery_list.json")
    ex.add_argument("-f", "--format", default="json", choices=["json", "md", "csv"])
    ex.set_defaults(func=cmd_export)

    ga = sub.add_parser("gap", help="简历缺口分析：对照岗位 JD 给出简历还缺什么（供简历写手补全）")
    ga.add_argument("--threshold", type=int, default=None, help="只分析匹配度 >= threshold 的已确认岗位（默认取 scoring.threshold=71）")
    ga.add_argument("--max", type=int, default=None, help="最多分析 N 个岗位")
    ga.add_argument("--resume", default="", help="简历路径（覆盖配置 profile.resume_path）")
    ga.add_argument("-o", "--output", default="data/resume_gap_report.md", help="缺口报告输出路径（默认 data/resume_gap_report.md）")
    ga.set_defaults(func=cmd_gap)

    t = sub.add_parser("selftest")
    t.set_defaults(func=cmd_selftest)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    # 统一工作目录为技能根：使 config 相对路径（resume_path、data/ 等）与
    # SKILL.md「工作目录：skills/岗位猎手/」约定一致，从任意目录运行都连贯。
    try:
        os.chdir(SKILL_ROOT)
    except OSError:
        pass
    main()
