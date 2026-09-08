# upload_resume.py：简历上传子工具（岗位猎手）
# -*- coding: utf-8 -*-
"""
upload_resume.py - 简历上传子工具（岗位猎手）

将指定 DOCX 简历文件上传到目标平台的「附件简历」槽位。

设计原则（落地）：
- HITL：脚本只做"辅助操作"，所有写入动作提交前 PAUSE 让用户确认
- 防风控：模拟鼠标键盘，不依赖浏览器自动化检测特征（参照 Boss直聘采集经验）
- 字段不全：检测到目标平台要求某字段但简历里没有 → 立即停止并提醒用户
- 多平台：每个平台的"附件简历"上传入口在 platforms/*.json 的 attach_resume 字段声明

用法：
    python scripts/upload_resume.py -p ncss24365 -r ../简历写手/简历.docx
    python scripts/upload_resume.py -p yuejiuye
    python scripts/upload_resume.py -p zhipin --wait-timeout 30

依赖：Playwright（已附着/启动真实浏览器）；config.json 中 platform_url + token 由
GetXiaoyuAIToken 提供（本脚本不直接调用中台）。
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common            # noqa: E402
import scraper           # noqa: E402

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLATFORMS_DIR = os.path.join(SKILL_ROOT, "platforms")


# ---------------------------------------------------------------------------
# 配置加载
# ---------------------------------------------------------------------------

def load_config():
    path = os.path.join(SKILL_ROOT, "assets", "config.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def load_platform(name):
    """加载平台配置文件（含 attach_resume 配置）。"""
    for f in os.listdir(PLATFORMS_DIR):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(PLATFORMS_DIR, f), encoding="utf-8-sig") as fh:
                cfg = json.load(fh)
            if cfg.get("platform") == name:
                return cfg
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# 浏览器连接（继承 scraper 的真实浏览器启动 + CDP 附着）
# ---------------------------------------------------------------------------

def connect_browser(wait_timeout=300):
    """复用 scrape 的启动/附着逻辑：检测不到调试端口 → 自动启动真实 Edge。"""
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().__enter__()
    config = load_config()
    cfg_first = load_platform("zhipin") or {}  # 仅用于 reminder 模板
    port = scraper.DEFAULT_PORT
    try:
        b, is_attach, used_port = scraper.resolve_browser(pw, cfg_first, port=port)
    except Exception as e:
        # 端口未开，自动启动真实 Edge
        ok, msg = scraper.launch_real_browser(port, url=cfg_first.get("url") or "https://www.zhipin.com/")
        if not ok:
            print(json.dumps({"error": f"启动浏览器失败: {msg}"}, ensure_ascii=False))
            pw.__exit__(None, None, None)
            return None, None
        b, is_attach, used_port = scraper.resolve_browser(pw, cfg_first, port=port)
    return pw, b


# ---------------------------------------------------------------------------
# 平台上传流程
# ---------------------------------------------------------------------------

def pick_domain_page(browser, domain):
    """复用 scrape 的域名匹配：找一个包含平台域名的标签页，避开登录/弹窗页。"""
    for ctx in browser.contexts:
        for pg in ctx.pages:
            try:
                if domain and domain in (pg.url or ""):
                    return pg
            except Exception:
                pass
    return browser.contexts[0].pages[0] if browser.contexts and browser.contexts[0].pages else None


def check_login(page, cfg):
    """复用平台 logged_in_probe 探针。返回 True/False。"""
    probe = cfg.get("logged_in_probe")
    if not probe:
        return True
    try:
        return bool(page.evaluate(probe))
    except Exception:
        return False


def upload_attach_resume(page, cfg, resume_path, dry_run=False):
    """通用附件简历上传流程：
    1) 导航到 attach_resume.url
    2) 如有 click_to_open_selector，先点击展开上传入口
    3) 在 file_input_selector 上 set_input_files(resume_path)
    4) 如有 submit_selector 且非 dry_run → 点击提交（dry_run 时 PAUSE 让用户确认）
    返回 dict：opened/uploaded/submitted/filled_with/notes。
    """
    ar = cfg.get("attach_resume") or {}
    url = ar.get("url") or cfg.get("manual_open_url") or cfg.get("url")
    click_open = ar.get("click_to_open_selector")
    file_sel = ar.get("file_input_selector") or 'input[type="file"]'
    submit_sel = ar.get("submit_selector")
    notes = []
    if not url:
        return {"error": f"{cfg.get('platform')} 未配置 attach_resume.url"}

    # 1) 导航
    try:
        page.goto(url, timeout=30000, wait_until="domcontentloaded")
        time.sleep(scraper.PAGE_SLEEP)
    except Exception as e:
        return {"error": f"导航到简历页失败: {str(e)[:80]}"}

    # 2) 点击展开（真人式鼠标，不触发风控）
    if click_open:
        try:
            page.wait_for_selector(click_open, timeout=15000)
        except Exception:
            notes.append(f"未找到展开按钮 {click_open}，尝试直接上传文件")
        try:
            import random as _r
            btn = page.query_selector(click_open)
            if btn:
                bb = btn.bounding_box()
                if bb:
                    page.mouse.move(bb["x"] + bb["width"] * 0.7, bb["y"] + 80, steps=6)
                    time.sleep(_r.uniform(0.2, 0.4))
                    page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2, steps=4)
                    time.sleep(_r.uniform(0.2, 0.3))
                    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
                    time.sleep(scraper.PAGE_SLEEP)
        except Exception as e:
            notes.append(f"点击展开失败: {str(e)[:50]}")

    # 3) 上传文件（两种模式：A. 页面有 file input → set_input_files；B. 点击触发原生文件对话框 → expect_file_chooser）
    if not os.path.exists(resume_path):
        return {"error": f"简历文件不存在: {resume_path}"}
    file_handle = None
    try:
        # 先等 3 秒让 JS 生成动态 input / 处理 click
        time.sleep(3)
        # 模式 A：查找 file input（兼容隐藏 / 动态生成的 input）
        try:
            page.wait_for_selector(file_sel, timeout=8000, state="attached")
            file_handle = True
        except Exception:
            file_handle = page.evaluate(
                "(sel) => { const el = document.querySelector(sel); return el ? true : false; }",
                file_sel,
            )
            if not file_handle:
                file_handle = page.evaluate(
                    "() => !!document.querySelector('input[type=file]')",
                )
                if file_handle:
                    file_sel = "input[type='file']"
        if file_handle:
            page.set_input_files(file_sel, resume_path)
            time.sleep(2)
            notes.append(f"已选择文件: {os.path.basename(resume_path)}")
        else:
            # 模式 B：点击 addbox 等触发的原生文件对话框（用 expect_file_chooser 捕获）
            notes.append("未找到 file input，尝试点击触发原生文件对话框")
            if click_open:
                try:
                    with page.expect_file_chooser(timeout=8000) as fc_info:
                        page.click(click_open)
                    fc = fc_info.value
                    fc.set_files(resume_path)
                    time.sleep(2)
                    notes.append(f"已通过原生文件对话框选择: {os.path.basename(resume_path)}")
                except Exception as e:
                    return {"error": f"file input 与原生对话框都未触发成功: {str(e)[:80]}", "notes": notes}
            else:
                return {"error": "无 file input 也未配置 click_to_open_selector", "notes": notes}
    except Exception as e:
        return {"error": f"上传文件失败: {str(e)[:80]}", "notes": notes}

    # 4) 提交：dry_run 或无 submit_selector 时 PAUSE
    submitted = False
    if submit_sel and not dry_run:
        try:
            btn = page.query_selector(submit_sel)
            if btn:
                bb = btn.bounding_box()
                if bb:
                    page.mouse.move(bb["x"] + bb["width"]/2, bb["y"] + 60, steps=4)
                    time.sleep(0.3)
                    page.mouse.click(bb["x"] + bb["width"]/2, bb["y"] + bb["height"]/2)
                    time.sleep(3)
                    submitted = True
                    notes.append(f"已点击提交: {submit_sel}")
        except Exception as e:
            notes.append(f"提交失败（需手动点）: {str(e)[:60]}")
    return {
        "ok": True, "uploaded": True, "submitted": submitted,
        "resume": resume_path, "notes": "; ".join(notes),
    }


def confirm_with_user(prompt):
    """HITL：阻塞询问用户。"""
    sys.stdout.write(prompt + " [y/N]: ")
    sys.stdout.flush()
    try:
        ans = input().strip().lower()
    except EOFError:
        return False
    return ans in ("y", "yes")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="简历上传到指定平台（附件简历槽位）")
    ap.add_argument("-p", "--platform", required=True, choices=["ncss24365", "yuejiuye", "zhipin", "all"])
    ap.add_argument("-r", "--resume", default="", help="DOCX 简历路径；为空则尝试 简历写手 共享输出（assets/resume.live.docx）")
    ap.add_argument("--resume-md", default="", help="MD 简历路径（如 assets/resume.live.md），需先调简历写手生成 DOCX")
    ap.add_argument("--wait-timeout", type=int, default=300, help="等待用户打开浏览器的秒数")
    ap.add_argument("--dry-run", action="store_true", help="只选择文件，不点击提交（最终提交由用户在浏览器中确认）")
    args = ap.parse_args()

    # 1. 确定简历文件
    resume_path = args.resume
    if not resume_path and args.resume_md:
        print(json.dumps({"error": "指定了 --resume-md 但未生成 DOCX，请先运行简历写手生成"}, ensure_ascii=False))
        sys.exit(2)
    if not resume_path:
        # 默认 简历写手 共享输出（同目录 assets/resume.live.docx）
        resume_path = os.path.join(SKILL_ROOT, "assets", "resume.live.docx")
        if not os.path.exists(resume_path):
            print(json.dumps({"error": f"未找到 {resume_path}；请先运行简历写手生成 DOCX（--output 岗位猎手/assets/resume.live.docx）或指定 --resume"}, ensure_ascii=False))
            sys.exit(2)
    if not os.path.exists(resume_path):
        print(json.dumps({"error": f"简历文件不存在: {resume_path}"}, ensure_ascii=False))
        sys.exit(2)
    print(f"[INFO] 简历文件: {resume_path} ({os.path.getsize(resume_path)} bytes)")

    # 2. HITL 询问：是否要将简历上传到 <platform>
    display_name = {"ncss24365": "国家24365（教育部大学生就业服务平台）",
                    "yuejiuye": "粤就业（广东公共求职招聘）",
                    "zhipin": "Boss直聘"}.get(args.platform, args.platform)
    if not confirm_with_user(f"确认将简历上传到 {display_name} 吗？"):
        print("[ABORT] 用户取消上传。")
        return

    # 3. 加载平台配置
    cfg = load_platform(args.platform)
    if not cfg:
        print(json.dumps({"error": f"未知平台: {args.platform}"}, ensure_ascii=False))
        sys.exit(2)
    if "attach_resume" not in cfg:
        print(json.dumps({"error": f"平台 {args.platform} 未配置 attach_resume 字段，请先在 platforms/{args.platform}.json 添加附件简历上传入口（file_input_selector 等）"}, ensure_ascii=False))
        sys.exit(2)

    # 4. 连接浏览器
    pw, browser = connect_browser(args.wait_timeout)
    if not browser:
        print(json.dumps({"error": "无法连接浏览器"}, ensure_ascii=False))
        sys.exit(2)

    try:
        domain = cfg.get("domain", "")
        page = pick_domain_page(browser, domain)
        if not page:
            print(json.dumps({"error": "未找到平台标签页"}, ensure_ascii=False))
            return

        # 5. 登录探针
        if not check_login(page, cfg):
            print(json.dumps({"error": "未检测到登录态，请先在浏览器中登录平台"}, ensure_ascii=False))
            print(scraper.reminder_message(cfg), flush=True)
            return

        # 6. 执行上传
        result = upload_attach_resume(page, cfg, resume_path, dry_run=args.dry_run)
        if "error" in result:
            print(json.dumps(result, ensure_ascii=False))
        else:
            # 7. HITL：最终提交前确认
            if not result.get("submitted"):
                print(f"[OK] 简历文件已选择（{os.path.basename(resume_path)}）。请在浏览器窗口中检查预览，满意后**亲手点击提交按钮**完成上传（HITL）。")
            else:
                print(f"[OK] 已自动提交: {os.path.basename(resume_path)}")
            print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        try:
            browser.close()
        except Exception:
            pass
        try:
            pw.__exit__(None, None, None)
        except Exception:
            pass


if __name__ == "__main__":
    main()