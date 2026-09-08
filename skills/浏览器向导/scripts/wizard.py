# wizard.py：浏览器向导 CLI（browser-wizard）
# -*- coding: utf-8 -*-
"""
wizard.py - 浏览器向导 CLI（browser-wizard）

命令：
  python wizard.py status  [-p all|yuejiuye|ncss24365|zhipin] [--live]
  python wizard.py attach  [-p <port>]
  python wizard.py login   -p <平台> [--timeout 300]
  python wizard.py verify  [-p <平台>]
  python wizard.py forget  [-p <平台>]
  python wizard.py selftest

输出：成功/失败均 JSON（失败 {"error": "..."}）。
安全：attach-only；绝不代填密码/验证码；未登录 -> PAUSE 等人。
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import browser as br  # noqa: E402
import probe as pb    # noqa: E402
import state as st    # noqa: E402

PLATFORMS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "platforms")
DEFAULT_PORT = 9222


def _load_platforms(filter_names=None):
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


def _sync_xiaoyuai_ref():
    """记录 GetXiaoyuAIToken 配置引用（token 唯一来源，哪个稳定用哪个）。"""
    skills_roots = [
        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "GetXiaoyuAIToken"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "GetXiaoyuAIToken"),
    ]
    ref = ""
    for root in skills_roots:
        p = os.path.join(root, "assets", "config.json")
        if os.path.exists(p):
            ref = p
            break
    if ref:
        try:
            with open(ref, encoding="utf-8-sig") as f:
                cfg = json.load(f)
            st.set_xiaoyuai_ref(ref, bool(cfg.get("token")))
        except Exception:
            st.set_xiaoyuai_ref(ref, False)


# ---------------------------------------------------------------------------
# 命令实现
# ---------------------------------------------------------------------------

def cmd_status(args):
    platforms = _load_platforms(None if args.platform == "all" else [args.platform])
    state = st.load_browser_state()
    result = {"browser": state.get("browser", {}), "platforms": {}}
    for plat, cfg in platforms.items():
        entry = state.get("platforms", {}).get(plat, {})
        result["platforms"][plat] = {
            "display_name": cfg.get("display_name", plat),
            "logged_in": bool(entry.get("logged_in")),
            "nickname": entry.get("nickname", ""),
            "verified_at": entry.get("verified_at", 0),
        }
    if args.live:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
            sys.exit(1)
        port = st.get_debug_port() or args.port or DEFAULT_PORT
        with sync_playwright() as p:
            try:
                b = br.connect_browser(p, port)
            except Exception as e:
                print(json.dumps({"error": f"CDP 实探失败（状态文件仍保留）: {e}"}, ensure_ascii=False))
                sys.exit(1)
            for plat, cfg in platforms.items():
                page = br.pick_dedicated_page(b, cfg.get("domain", ""))
                logged = pb.login_probe(page, cfg)
                nick = pb.nickname_probe(page, cfg) if logged else ""
                result["platforms"][plat]["live_probe"] = {"logged_in": logged, "nickname": nick}
            # 【安全】不调用 b.close()：attach 模式下不得主动关闭任何页面/标签（用户可自行处理探测页）
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_attach(args):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
        sys.exit(1)
    port = args.port or st.get_debug_port() or br.discover_chrome_port() or DEFAULT_PORT
    with sync_playwright() as p:
        try:
            b = br.connect_browser(p, port)
        except Exception as e:
            print(json.dumps({"error": f"CDP 连接失败（确认浏览器已以 --remote-debugging-port={port} 启动且已登录）: {e}"}, ensure_ascii=False))
            sys.exit(1)
        st.set_browser_info("cdp-attach", port, time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        result = {"ok": True, "port": port, "platforms": {}}
        for plat, cfg in _load_platforms().items():
            page = br.pick_dedicated_page(b, cfg.get("domain", ""))
            logged = pb.login_probe(page, cfg)
            nick = pb.nickname_probe(page, cfg) if logged else ""
            if logged:
                st.mark_logged_in(plat, nick)
            else:
                st.mark_logged_out(plat)
            result["platforms"][plat] = {"logged_in": logged, "nickname": nick}
        _sync_xiaoyuai_ref()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        # 【安全】不调用 b.close()：attach 模式下不得主动关闭任何页面/标签


def cmd_login(args):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
        sys.exit(1)
    cfg = _load_platforms([args.platform]).get(args.platform)
    if not cfg:
        print(json.dumps({"error": f"未知平台: {args.platform}"}, ensure_ascii=False))
        sys.exit(1)
    entry = cfg.get("login_url") or cfg.get("url", "")

    # 【禁止脚本拉起浏览器】只附着用户亲手打开的调试浏览器；未检测到时发提醒并等待
    port = args.port or st.get_debug_port() or br.discover_chrome_port()
    if not port:
        print(br.reminder_message(cfg), flush=True)
        print(f"[INFO] 等待你手动打开浏览器（--remote-debugging-port）并完成登录，最多 {args.timeout} 秒……", flush=True)
        port = br.wait_for_debug_port(timeout=args.timeout)
        if not port:
            print(json.dumps({"error": f"等待超时：未检测到调试端口。请自行打开浏览器并确认以 --remote-debugging-port 启动。"}, ensure_ascii=False))
            sys.exit(1)

    with sync_playwright() as p:
        try:
            b = br.connect_browser(p, port)
        except Exception as e:
            print(json.dumps({"error": f"CDP 连接失败（确认浏览器已以 --remote-debugging-port={port} --remote-allow-origins=* 启动且已登录）: {e}"}, ensure_ascii=False))
            sys.exit(1)
        page = br.pick_dedicated_page(b, cfg.get("domain", ""))
        cur = page.url or ""
        if cfg.get("domain") not in cur:
            if cur in ("about:blank", "", "chrome-error://chromewebdata/"):
                try:
                    page.goto(entry, timeout=30000, wait_until="domcontentloaded")
                except Exception as e:
                    print(json.dumps({"error": f"跳转 {entry} 失败: {e}"}, ensure_ascii=False))
                    sys.exit(1)
            else:
                new_page = br.open_new_tab(b, entry)
                if new_page is not None:
                    page = new_page
        nick = pb.ensure_login(page, cfg, timeout=args.timeout)
        if nick is None:
            sys.exit(1)
        st.mark_logged_in(args.platform, nick)
        st.set_browser_info("cdp-attach", port, time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        _sync_xiaoyuai_ref()
        print(json.dumps({"ok": True, "platform": args.platform, "logged_in": True, "nickname": nick, "attach_only": True}, ensure_ascii=False))
        # 附着模式不关闭浏览器（保留用户登录态）


def cmd_verify(args):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
        sys.exit(1)
    cfg = _load_platforms([args.platform]).get(args.platform)
    if not cfg:
        print(json.dumps({"error": f"未知平台: {args.platform}"}, ensure_ascii=False))
        sys.exit(1)
    port = args.port or st.get_debug_port() or br.discover_chrome_port()
    if not port:
        print(json.dumps({"error": "未发现调试端口。请先用 attach 或手动以 --remote-debugging-port 启动浏览器。"}, ensure_ascii=False))
        sys.exit(1)
    with sync_playwright() as p:
        try:
            b = br.connect_browser(p, port)
        except Exception as e:
            print(json.dumps({"error": f"CDP 连接失败: {e}"}, ensure_ascii=False))
            sys.exit(1)
        page = br.pick_dedicated_page(b, cfg.get("domain", ""))
        logged = pb.login_probe(page, cfg)
        nick = pb.nickname_probe(page, cfg) if logged else ""
        if logged:
            st.mark_logged_in(args.platform, nick)
        else:
            st.mark_logged_out(args.platform)
        print(json.dumps({"platform": args.platform, "logged_in": logged, "nickname": nick}, ensure_ascii=False))
        # 【安全】不调用 b.close()：attach 模式下不得主动关闭任何页面/标签


def cmd_close(args):
    """【显式关闭指令】仅当用户明确下达关闭指令时才允许关闭标签页。

    默认只关闭「匹配平台域名」的页（即工具自建的专属页）；--all-tabs 关闭当前浏览器全部标签。
    无用户明确指令，绝不主动关闭任何页面/标签/浏览器（安全硬规则）。
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
        sys.exit(1)
    port = args.port or st.get_debug_port() or br.discover_chrome_port()
    if not port:
        print(json.dumps({"error": "未发现调试端口。请先 attach 或手动以 --remote-debugging-port 启动浏览器。"}, ensure_ascii=False))
        sys.exit(1)
    domain = ""
    if args.platform != "all":
        cfg = _load_platforms([args.platform]).get(args.platform)
        if not cfg:
            print(json.dumps({"error": f"未知平台: {args.platform}"}, ensure_ascii=False))
            sys.exit(1)
        domain = cfg.get("domain", "")
    with sync_playwright() as p:
        try:
            b = br.connect_browser(p, port)
        except Exception as e:
            print(json.dumps({"error": f"CDP 连接失败: {e}"}, ensure_ascii=False))
            sys.exit(1)
        closed = 0
        kept = 0
        for ctx in b.contexts:
            for pg in list(ctx.pages):
                try:
                    if args.all_tabs or (domain and domain in (pg.url or "")):
                        pg.close()
                        closed += 1
                    else:
                        kept += 1
                except Exception:
                    kept += 1
        print(json.dumps({
            "ok": True, "closed": closed, "kept": kept,
            "scope": "all_tabs" if args.all_tabs else (domain or "all"),
            "hint": "本次关闭是响应你的显式指令；无指令时本工具从不主动关闭页面。",
        }, ensure_ascii=False, indent=2))


def cmd_forget(args):
    path = st.mark_logged_out(args.platform)
    print(json.dumps({"ok": True, "platform": args.platform, "logged_in": False, "state_path": path}, ensure_ascii=False))


def cmd_selftest(args):
    """无需浏览器：状态读写往返、URL 登录标记、通道降级顺序自检。"""
    results = []

    # 1) 状态读写往返（写入默认状态文件后清理，不留痕迹）
    st.mark_logged_in("selftest", "测试用户")
    loaded = st.load_browser_state()
    roundtrip_ok = (
        isinstance(loaded, dict)
        and "platforms" in loaded
        and loaded.get("platforms", {}).get("selftest", {}).get("logged_in") is True
    )
    st.mark_logged_out("selftest")
    results.append(("state_roundtrip", roundtrip_ok))

    # 2) URL 登录标记
    results.append(("url_login_marker", pb.url_login_state("https://x.com/login") == "login"))
    results.append(("url_ok_marker", pb.url_login_state("https://job.ncss.cn/home") == "ok"))

    # 3) 提醒消息模板（禁止脚本拉起浏览器，须提醒用户自行打开）
    remind = br.reminder_message({"manual_open_url": "https://www.zhipin.com/"})
    results.append(("reminder_message",
                    "为了您的信息安全，请自行打开浏览器。附：https://www.zhipin.com/" == remind))
    # 4) 无 launch_browser（安全硬规则：不得脚本拉起浏览器）
    results.append(("no_script_launch", not hasattr(br, "launch_browser")))
    # 5) close 为显式指令命令（安全硬规则：无用户指令禁止主动关闭页面/标签）
    results.append(("close_is_explicit_cmd", callable(globals().get("cmd_close"))))

    ok = all(flag for _, flag in results)
    for name, flag in results:
        print(f"  [{'PASS' if flag else 'FAIL'}] {name}")
    print(json.dumps({"selftest": "PASS" if ok else "FAIL", "checks": len(results)}, ensure_ascii=False))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description="浏览器向导 - 浏览器开/接管与登录态统一管家")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("status")
    c.add_argument("-p", "--platform", default="all")
    c.add_argument("--live", action="store_true", help="附加 CDP 实探（需要 playwright 且浏览器已开调试端口）")
    c.add_argument("--port", type=int, default=0, help="CDP 端口（实探时）")
    c.set_defaults(func=cmd_status)

    a = sub.add_parser("attach")
    a.add_argument("-p", "--port", type=int, default=0, help="CDP 端口，默认自动发现")
    a.set_defaults(func=cmd_attach)

    l = sub.add_parser("login")
    l.add_argument("-p", "--platform", required=True)
    l.add_argument("--timeout", type=int, default=pb.LOGIN_TIMEOUT)
    l.add_argument("--port", type=int, default=0)
    l.set_defaults(func=cmd_login)

    v = sub.add_parser("verify")
    v.add_argument("-p", "--platform", required=True)
    v.add_argument("--port", type=int, default=0)
    v.set_defaults(func=cmd_verify)

    f = sub.add_parser("forget")
    f.add_argument("-p", "--platform", required=True)
    f.set_defaults(func=cmd_forget)

    cl = sub.add_parser("close",
                        help="【显式关闭指令】仅当用户明确要求时关闭标签页：默认只关匹配平台域名的页，--all-tabs 关全部")
    cl.add_argument("-p", "--platform", default="all")
    cl.add_argument("--all-tabs", action="store_true", help="关闭当前浏览器全部标签（需用户明确指令）")
    cl.add_argument("--port", type=int, default=0)
    cl.set_defaults(func=cmd_close)

    t = sub.add_parser("selftest")
    t.set_defaults(func=cmd_selftest)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
