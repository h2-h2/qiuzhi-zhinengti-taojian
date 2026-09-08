# chat.py：聊天小能手 CLI（chat-pro）
# -*- coding: utf-8 -*-
"""
chat.py - 聊天小能手 CLI（chat-pro）

命令：
  python chat.py greet   [-p 平台] [--ids a,b] [--limit 20]
  python chat.py review  --text "招呼语"
  python chat.py send    -p zhipin [--job-id X --text "招呼语"] [--yes] [--force]
  python chat.py monitor [-p zhipin]
  python chat.py selftest

安全（行业方案 原样保留）：
  - send 默认 dry-run；必须 --yes 且处于发送时间窗内才真正发送；
  - 日上限 30、发送间隔高斯 60-180s、5% 休息日（--force 可跳过休息日）；
  - 绝不自动投递；招呼语发送前必须人工确认（greet 只生成 + 自审）。
"""

import argparse
import json
import os
import random
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai            # noqa: E402
import common        # noqa: E402
import monitor       # noqa: E402
import throttle      # noqa: E402
import type as typ   # noqa: E402

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PORT = 9222


def load_config():
    path = os.path.join(SKILL_ROOT, "assets", "config.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


# ---------------------------------------------------------------------------
# 岗位猎手 jobs.db 只读/回写（只动 greeting / status 两列）
# ---------------------------------------------------------------------------

def find_jobs_db():
    skills_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates = [
        os.environ.get("JOBHUNTER_DB", ""),
        os.path.join(skills_root, "岗位猎手", "data", "jobs.db"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "岗位猎手", "data", "jobs.db"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def _load_cdp_client():
    """动态加载「岗位猎手」的 CDP 代理客户端（cdp_client.py + runtime/cdp-proxy.mjs）。

    经实测：Boss直聘对 Playwright 直连有检测（页面加载不稳定），
    而 Node CDP 代理通道（3456）稳定可用——岗位猎手采集/聊天操作均走此通道。
    返回 (cdp_module, error)。
    """
    skills_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates = [
        os.environ.get("JOBHUNTER_SCRIPTS", ""),
        os.path.join(skills_root, "岗位猎手", "scripts"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "岗位猎手", "scripts"),
    ]
    import importlib
    for cdir in candidates:
        if not cdir or not os.path.isdir(cdir):
            continue
        sys.path.insert(0, cdir)
        try:
            mod = importlib.import_module("cdp_client")
            return mod, None
        except Exception as e:
            sys.path.pop(0)
            return None, f"岗位猎手 cdp_client 加载失败: {e}"
    return None, "未找到「岗位猎手/scripts/cdp_client.py（CDP 代理客户端）。请确认岗位猎手已同步。"""


def _read_jobs(status, ids=None, limit=None):
    db_path = find_jobs_db()
    if not db_path:
        return None, "未找到「岗位猎手」的 jobs.db。请先运行 岗位猎手 scrape/score/confirm。"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    sql = "SELECT * FROM jobs WHERE status=?"
    params = [status]
    if ids:
        sql += " AND id IN (%s)" % ",".join("?" * len(ids))
        params += ids
    sql += " ORDER BY created_at ASC"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()
    return rows, None


def _update_greeting_and_status(job_id, greeting, status="ready"):
    db_path = find_jobs_db()
    if not db_path:
        return False
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE jobs SET greeting=?, status=?, updated_at=? WHERE id=?",
                 (greeting, status, time.strftime("%Y-%m-%d %H:%M:%S"), job_id))
    conn.commit()
    conn.close()
    return True


# ---------------------------------------------------------------------------
# 发送日志（日上限）
# ---------------------------------------------------------------------------

def _send_log_path():
    return os.path.join(SKILL_ROOT, "data", "send_log.json")


def _read_send_count():
    path = _send_log_path()
    if not os.path.exists(path):
        return 0
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("date") == time.strftime("%Y-%m-%d"):
            return int(data.get("count", 0))
    except Exception:
        pass
    return 0


def _record_send(count=1):
    path = _send_log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"date": time.strftime("%Y-%m-%d"), "count": _read_send_count() + count}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------

def cmd_greet(args):
    config = load_config()
    assistant_id = (config.get("ai", {}) or {}).get("assistant_id", "")
    if not assistant_id:
        print(json.dumps({"error": "未配置 ai.assistant_id（小禹AI中台智能体 ID）。请填 聊天小能手/assets/config.json。"}, ensure_ascii=False))
        sys.exit(1)
    ids = args.ids.split(",") if args.ids else None
    jobs, err = _read_jobs("approved", ids=ids, limit=args.limit)
    if err:
        print(json.dumps({"error": err}, ensure_ascii=False))
        sys.exit(1)
    if not jobs:
        print(json.dumps({"error": "没有 approved 状态的岗位。请先运行 岗位猎手 confirm。"}, ensure_ascii=False))
        sys.exit(1)

    resume = ""
    rp = config.get("profile", {}).get("resume_path", "")
    if not rp or not os.path.exists(rp):
        print(json.dumps({"error": "无法读取简历：请配置 聊天小能手/assets/config.json 的 profile.resume_path（招呼语严禁捏造经历，无简历不生成）"}, ensure_ascii=False))
        sys.exit(1)
    with open(rp, encoding="utf-8") as f:
        resume = f.read()[:1500]

    ok_list, failed = ai.generate_greetings(config, jobs, resume_summary=resume)
    updated = 0
    for job, greeting in ok_list:
        _update_greeting_and_status(job["id"], greeting, "ready")
        updated += 1
    print(json.dumps({
        "ok": True, "generated": updated, "failed": len(failed),
        "threshold": config.get("ai", {}).get("greeting_review_threshold", 7.0),
    }, ensure_ascii=False, indent=2))
    for job, greeting in ok_list[:5]:
        print(f"\n  [{job.get('title','')}] {greeting}")


def cmd_review(args):
    config = load_config()
    dummy_job = {"title": "示例岗位", "company": "示例公司"}
    review = ai.review_greeting(args.text, dummy_job, config)
    if review is None:
        print(json.dumps({"error": "自审返回无法识别或中台调用失败"}, ensure_ascii=False))
        sys.exit(1)
    print(json.dumps(review, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# send_resume：按岗位生成定制简历 docx（参考 BossHunter 设计）
# 流程（纯本地，不点同意按钮，不调 CDP）：
#   1) 从 jobs.db 读岗位信息（title/company/jd）
#   2) 读基础简历 resume.live.md（profile.resume_path）
#   3) 解析 md → generate_resume_docx.py 期望的 JSON
#   4) subprocess 调 generate_resume_docx.py 生成 docx
#   5) 输出 docx 路径 + 提示手动发送 / 或在聊天窗口点【同意】
# 不依赖 token/登录态（生成 docx 纯本地）。
# ---------------------------------------------------------------------------

import re as _re_send
import subprocess as _subprocess_send


def _parse_md_resume_to_data(md_text):
    """把 resume.live.md 解析为 generate_resume_docx.py 期望的 JSON 数据结构。"""
    md_text = (md_text or "").strip()
    if not md_text:
        return None
    lines_all = md_text.splitlines()
    name = ""
    if lines_all and lines_all[0].startswith("# "):
        name = lines_all[0][2:].strip()
    intent = phone = email = location = ""
    if len(lines_all) >= 2 and not lines_all[1].startswith("## "):
        for part in _re_send.split(r"\s*[|｜]\s*", lines_all[1]):
            m = _re_send.match(r"(求职意向|电话|邮箱|所在地|学校)\s*[:：]\s*(.+)", part.strip())
            if not m:
                continue
            k, v = m.group(1), m.group(2).strip()
            if k == "求职意向":
                intent = v
            elif k == "电话":
                phone = v
            elif k == "邮箱":
                email = v
            elif k in ("所在地", "学校") and not location:
                location = v
    sections = []
    current_title = None
    current_lines = []
    for ln in lines_all:
        if ln.startswith("## "):
            if current_title is not None:
                sections.append({"title": current_title, "lines": current_lines})
            current_title = ln[3:].strip()
            current_lines = []
        else:
            if current_title is not None:
                current_lines.append(ln)
    if current_title is not None:
        sections.append({"title": current_title, "lines": current_lines})
    sections = [s for s in sections if s["title"]]
    if not sections:
        sections = [{"title": "简历", "lines": [ln for ln in lines_all[1:] if ln.strip()]}]
    return {
        "姓名": name,
        "电话": phone,
        "邮箱": email,
        "所在地": location,
        "求职意向": intent,
        "sections": sections,
    }


def _find_gen_docx_script():
    """定位「简历写手/scripts/generate_resume_docx.py」。"""
    skills_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for c in [
        os.environ.get("RESUME_WRITER_SCRIPTS", ""),
        os.path.join(skills_root, "简历写手", "scripts", "generate_resume_docx.py"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "简历写手", "scripts", "generate_resume_docx.py"),
    ]:
        if c and os.path.exists(c):
            return c
    return None


def cmd_send_resume(args):
    """按岗位生成定制简历 docx（不点同意按钮；纯本地）。"""
    config = load_config()
    profile = config.get("profile", {}) or {}
    resume_path = profile.get("resume_path", "") or ""
    if not resume_path:
        print(json.dumps({"error": "未配置 profile.resume_path（请先在「简历写手」生成简历并落盘到 岗位猎手/assets/resume.live.md）"}, ensure_ascii=False))
        sys.exit(1)
    if not os.path.isabs(resume_path):
        resume_path = os.path.join(SKILL_ROOT, resume_path)
    if not os.path.exists(resume_path):
        print(json.dumps({"error": f"简历文件不存在: {resume_path}"}, ensure_ascii=False))
        sys.exit(1)
    db_path = find_jobs_db()
    job = None
    if db_path and args.job_id:
        try:
            import sqlite3 as _sq
            _conn = _sq.connect(db_path)
            _conn.row_factory = _sq.Row
            _row = _conn.execute("SELECT * FROM jobs WHERE id=? LIMIT 1", (args.job_id,)).fetchone()
            _conn.close()
            if _row:
                job = dict(_row)
        except Exception as e:
            print(json.dumps({"error": f"读 jobs.db 失败: {e}"}, ensure_ascii=False))
            sys.exit(1)
    if args.job_id and not job:
        print(json.dumps({"error": f"未找到 job_id={args.job_id} 的岗位（请确认已 scrape/confirm 产生该岗位）"}, ensure_ascii=False))
        sys.exit(1)
    with open(resume_path, encoding="utf-8") as f:
        md_text = f.read()
    resume_data = _parse_md_resume_to_data(md_text)
    if not resume_data:
        print(json.dumps({"error": f"简历文件为空或格式异常: {resume_path}"}, ensure_ascii=False))
        sys.exit(1)
    if args.out:
        out_path = args.out
        if not os.path.isabs(out_path):
            out_path = os.path.join(SKILL_ROOT, out_path)
    else:
        os.makedirs(os.path.join(SKILL_ROOT, "data"), exist_ok=True)
        suffix = (args.job_id or "base").replace("/", "_").replace("\\", "_")[:50]
        out_path = os.path.join(SKILL_ROOT, "data", f"tailored_resume_{suffix}.docx")
    gen_script = _find_gen_docx_script()
    if not gen_script:
        print(json.dumps({"error": "未找到「简历写手/scripts/generate_resume_docx.py」（请确认套件 7 目录平级部署）"}, ensure_ascii=False))
        sys.exit(1)
    import tempfile as _tmp
    with _tmp.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        json.dump(resume_data, tf, ensure_ascii=False)
        tmp_json = tf.name
    cmd = [_subprocess_send.sys.executable, gen_script,
           "--data", f"@{tmp_json}",
           "--output", out_path,
           "--json"]
    try:
        proc = _subprocess_send.run(cmd, capture_output=True, text=True, timeout=60, encoding="utf-8")
    except Exception as e:
        try:
            os.unlink(tmp_json)
        except OSError:
            pass
        print(json.dumps({"error": f"调 generate_resume_docx.py 失败: {e}"}, ensure_ascii=False))
        sys.exit(1)
    finally:
        try:
            os.unlink(tmp_json)
        except OSError:
            pass
    if proc.returncode != 0:
        print(json.dumps({"error": f"generate_resume_docx.py 退出码 {proc.returncode}", "stderr": proc.stderr[-500:]}, ensure_ascii=False))
        sys.exit(1)
    try:
        gen_result = json.loads(proc.stdout.strip().split("\n")[-1])
    except Exception:
        gen_result = {"ok": True, "output": out_path}
    result = {
        "ok": True,
        "intent": "send_resume",
        "platform": args.platform,
        "job": {
            "id": args.job_id or None,
            "title": (job or {}).get("title", ""),
            "company": (job or {}).get("company", ""),
            "city": (job or {}).get("city", ""),
        },
        "output_docx": out_path,
        "generator_result": gen_result,
        "design": "不点同意按钮（避免覆盖账号附件简历的定制优化）",
        "hint": "请把上述 docx 手动发送给 HR；也可在 Boss直聘 聊天窗口直接点【同意】按钮用平台附件简历",
        "for_tailored": "本命令为快速版本（用基础简历）。如需针对本岗位深度定制（突出 JD 关键词/补缺漏），请`chat.py tailor_resume --job-id X`（按 JD 定制，含诊断报告）",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# tailor_resume：按 JD 定制简历（项目经历修改专家方法论）—— send_resume 的升级版
# 触发：HR 要简历（聊天小能手 monitor 识别「附件简历请求」卡片）后调用。
# 流程（纯本地，不点同意，不调 CDP，不上传附件）：
#   1) 从 jobs.db 读岗位 JD（scrape --enrich-detail 已写入；缺则回退基础）
#   2) 读基础简历 resume.live.md → 解析为 data
#   3) 调「简历写手/scripts/tailor_resume.py」做 JD×经历诊断 + 重组
#   4) 生成「按岗位定制 docx」+「JD 诊断报告 md」输出
#   5) 提示用户手动上传 docx 到 Boss直聘「附件简历」槽位 / 或点同意
# 安全：绝不自动点同意、绝不自动上传、绝不虚构（硬校验）。
# ---------------------------------------------------------------------------


def _find_tailor_script():
    """定位「简历写手/scripts/tailor_resume.py」。"""
    skills_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for c in [
        os.environ.get("RESUME_WRITER_SCRIPTS", ""),
        os.path.join(skills_root, "简历写手", "scripts", "tailor_resume.py"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "简历写手", "scripts", "tailor_resume.py"),
    ]:
        if c and os.path.exists(c):
            return c
    return None


def cmd_tailor_resume(args):
    """按 JD 定制简历 docx + 诊断报告（纯本地）。"""
    config = load_config()
    profile = config.get("profile", {}) or {}
    resume_path = profile.get("resume_path", "") or ""
    if not resume_path:
        print(json.dumps({"error": "未配置 profile.resume_path（请先在「简历写手」生成简历并落盘到 岗位猎手/assets/resume.live.md）"}, ensure_ascii=False))
        sys.exit(1)
    if not os.path.isabs(resume_path):
        resume_path = os.path.join(SKILL_ROOT, resume_path)
    if not os.path.exists(resume_path):
        print(json.dumps({"error": f"简历文件不存在: {resume_path}"}, ensure_ascii=False))
        sys.exit(1)

    # 1) 读岗位 + JD（来自 jobs.db）
    job = None
    jd_text = ""
    db_path = find_jobs_db()
    if db_path and args.job_id:
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM jobs WHERE id=? LIMIT 1", (args.job_id,)).fetchone()
            conn.close()
            if row:
                job = dict(row)
                jd_text = (job.get("jd") or "").strip()
        except Exception as e:
            print(json.dumps({"warning": f"读 jobs.db 失败: {e}"}, ensure_ascii=False))
    # 覆盖 JD（用户显式提供）
    if args.jd_file and os.path.exists(args.jd_file):
        jd_text = open(args.jd_file, encoding="utf-8").read()
    elif args.jd_text:
        jd_text = args.jd_text

    # 缺 JD 时诚实降级
    if not jd_text and not args.no_tailor:
        print(json.dumps({
            "warning": "未找到 JD（job-id 无效 / 未 enrich / 未提供 --jd-file/--jd-text）",
            "hint": "scrape 时加 --enrich-detail 补 JD；或 `chat.py tailor_resume --job-id X --jd-text \"...\"` 手传；或用 `chat.py send_resume --job-id X` 走基础版",
            "fallback": "将走基础版（不调用 JD 定制）",
        }, ensure_ascii=False))
        args.no_tailor = True

    # 2) 输出路径
    if args.out_docx:
        out_docx = args.out_docx
        if not os.path.isabs(out_docx):
            out_docx = os.path.join(SKILL_ROOT, out_docx)
    else:
        os.makedirs(os.path.join(SKILL_ROOT, "data"), exist_ok=True)
        suffix = (args.job_id or "base").replace("/", "_").replace("\\", "_")[:50]
        out_docx = os.path.join(SKILL_ROOT, "data", f"tailored_resume_{suffix}.docx")
    if args.out_report:
        out_report = args.out_report
        if not os.path.isabs(out_report):
            out_report = os.path.join(SKILL_ROOT, out_report)
    else:
        out_report = out_docx.replace(".docx", "_diagnosis.md")

    # 降级走基础版（无 JD 或 --no-tailor）
    if args.no_tailor:
        gen_script = _find_gen_docx_script()
        if not gen_script:
            print(json.dumps({"error": "未找到 generate_resume_docx.py"}, ensure_ascii=False))
            sys.exit(1)
        with open(resume_path, encoding="utf-8") as f:
            md_text = f.read()
        base_data = _parse_md_resume_to_data(md_text)
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(base_data, tf, ensure_ascii=False)
            tmp_json = tf.name
        try:
            proc = _subprocess_send.run(
                [sys.executable, gen_script, "--data", f"@{tmp_json}",
                 "--output", out_docx, "--json"],
                capture_output=True, text=True, timeout=60, encoding="utf-8",
            )
        finally:
            try:
                os.unlink(tmp_json)
            except OSError:
                pass
        if proc.returncode != 0:
            print(json.dumps({"error": f"基础版生成失败: {proc.stderr[-500:]}"}, ensure_ascii=False))
            sys.exit(1)
        print(json.dumps({
            "ok": True, "intent": "tailor_resume", "mode": "no_tailor",
            "output_docx": out_docx, "output_report": None,
            "hint": "基础版生成完成（未走 JD 定制）",
        }, ensure_ascii=False, indent=2))
        return

    tailor_script = _find_tailor_script()
    if not tailor_script:
        print(json.dumps({"error": "未找到「简历写手/scripts/tailor_resume.py」（请确认套件 7 目录平级部署）"}, ensure_ascii=False))
        sys.exit(1)

    cmd = [
        sys.executable, tailor_script,
        "--job-id", args.job_id or "",
        "--resume-md", resume_path,
        "--out-docx", out_docx,
        "--out-report", out_report,
        "--json",
    ]
    if args.no_llm:
        cmd.append("--no-llm")
    if getattr(args, "no_humanize", False):
        cmd.append("--no-humanize")
    if getattr(args, "add_confirmed", ""):
        cmd.append("--add-confirmed")
        cmd.append(args.add_confirmed)
    rms = getattr(args, "rewrite_min_score", None)
    if rms:
        cmd.append("--rewrite-min-score")
        cmd.append(str(rms))
    proc = _subprocess_send.run(cmd, capture_output=True, text=True, timeout=180, encoding="utf-8")
    if proc.returncode != 0:
        print(json.dumps({
            "error": f"tailor_resume.py 退出码 {proc.returncode}",
            "stderr": proc.stderr[-500:],
            "stdout_tail": proc.stdout[-500:],
        }, ensure_ascii=False))
        sys.exit(1)
    try:
        gen_result = json.loads(proc.stdout.strip())
    except Exception:
        gen_result = {}

    result = {
        "ok": True,
        "intent": "tailor_resume",
        "platform": args.platform,
        "job": {
            "id": args.job_id or None,
            "title": (job or {}).get("title", "") if job else "",
            "company": (job or {}).get("company", "") if job else "",
            "city": (job or {}).get("city", "") if job else "",
            "salary": (job or {}).get("salary", "") if job else "",
        },
        "jd_chars": len(jd_text),
        "output_docx": out_docx,
        "output_report": out_report if os.path.exists(out_report) else None,
        "generator_result": gen_result,
        "humanized_jd": gen_result.get("humanized_jd"),
        "gap_suggestions": gen_result.get("gap_suggestions") or [],
        "confirmed_additions": gen_result.get("confirmed_additions") or [],
        "rewrite": gen_result.get("rewrite"),
        "validation": gen_result.get("validation"),
        "design": "不点同意按钮（避免覆盖账号附件简历的定制优化）；不自动上传（避免覆盖用户已上传的附件）",
        "hint": "请把上述 docx 手动上传到 Boss直聘「附件简历」槽位（或在聊天窗口点【同意】使用平台附件）；上传前先读诊断报告确认无虚构嫌疑",
        "next_steps": [
            f"1. 读诊断报告 `{out_report}` 看 JD 人话版 + 匹配度 + 缺口建议（gap_suggestions）",
            "2. 若采纳缺口建议：确认编号后重跑 `chat.py tailor_resume --job-id X --add-confirmed 1,2` 并入（HITL 两步确认）",
            f"3. 打开定制 docx `{out_docx}` 检查内容（含已确认并入的新增项，把『待如实补充』占位换成真实内容）",
            "4. 满意后：登录 Boss直聘 → 我的 → 附件简历 → 替换为新 docx",
            "5. 回到聊天窗口点【同意】按钮（HR 已发起要简历）",
        ],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))



def _reminder(config, platform):
    """提醒消息：为了您的信息安全，请自行打开浏览器。附：<平台网址>"""
    sel = (config.get("chat_selectors", {}) or {}).get(platform, {}) or {}
    url = sel.get("manual_open_url") or sel.get("chat_url") or ""
    return f"为了您的信息安全，请自行打开浏览器。附：{url}"


def _port_alive(port, timeout=0.6):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def _attach_browser(port):
    from playwright.sync_api import sync_playwright
    p = sync_playwright().start()
    try:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    except Exception as e:
        p.stop()
        raise RuntimeError(f"CDP 连接失败（确认浏览器已以 --remote-debugging-port={port} --remote-allow-origins=* 启动且已登录）: {e}")
    return p, browser


def check_page_available(page):
    """空页 / '访问的页面不存在' / 'Oops!' 检测（sender.py 同款）。返回 (ok, err_code)。"""
    try:
        title = page.title() or ""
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
        return True, ""
    except Exception:
        return False, "page_evaluate_failed"


def cmd_send(args):
    config = load_config()
    throttle_cfg = config.get("throttle", {}) if isinstance(config, dict) else {}
    sel_cfg = (config.get("chat_selectors", {}) or {}).get(args.platform, {})
    chat_url = sel_cfg.get("chat_url", "")
    if not chat_url:
        print(json.dumps({"error": f"平台「{args.platform}」未配置 chat_url（该平台无 IM 聊天能力或未填选择器）"}, ensure_ascii=False))
        sys.exit(1)

    # 待发内容：--job-id/--text 或 读 ready 岗位
    if args.job_id and args.text:
        targets = [{"id": args.job_id, "title": "", "company": "", "greeting": args.text, "chat_url": ""}]
    else:
        jobs, err = _read_jobs("ready")
        if err:
            print(json.dumps({"error": err}, ensure_ascii=False))
            sys.exit(1)
        targets = [j for j in jobs if j.get("greeting")]
        if not targets:
            print(json.dumps({"error": "没有 ready 且带招呼语的岗位。请先运行 greet。"}, ensure_ascii=False))
            sys.exit(1)
        if args.job_id:
            targets = [t for t in targets if t["id"] == args.job_id]
        elif args.ids:
            want = set(args.ids.split(","))
            targets = [t for t in targets if t["id"] in want]
            if not targets:
                print(json.dumps({"error": f"--ids 指定的岗位均非 ready 状态: {args.ids}"}, ensure_ascii=False))
                sys.exit(1)

    # 【多岗位选择】询问用户发哪几个（不在一棵树上吊死；--ids 已指定则跳过）
    if not (args.job_id and args.text) and not args.ids and len(targets) > 1:
        print(json.dumps({"candidates": [
            {"no": i + 1, "id": t["id"], "title": t.get("title", ""), "company": t.get("company", "")}
            for i, t in enumerate(targets)
        ]}, ensure_ascii=False, indent=2))
        print("\n以上是待发送的岗位。建议多选几个增加入职概率：", flush=True)
        print("  - 输入编号（逗号分隔，如 1,3,5）→ 只发这几个", flush=True)
        print("  - 输入 a / all → 全部发送", flush=True)
        print("  - 直接回车 → 全部发送", flush=True)
        try:
            raw = input("请选择要发送的岗位编号（回车=全部）: ").strip()
        except (EOFError, KeyboardInterrupt):
            raw = ""
        if raw and raw.lower() not in ("a", "all"):
            try:
                nums = [int(x) for x in re.split(r"[,\s，]+", raw) if x.strip()]
            except ValueError:
                print(json.dumps({"error": "编号格式不正确，请用逗号分隔（如 1,3,5）"}, ensure_ascii=False))
                sys.exit(1)
            picked = []
            for n in nums:
                if 1 <= n <= len(targets):
                    picked.append(targets[n - 1])
            if not picked:
                print(json.dumps({"error": "没有有效的编号"}, ensure_ascii=False))
                sys.exit(1)
            targets = picked
            print(f"已选择 {len(targets)} 个岗位: " + " / ".join(t.get("title", "")[:15] for t in targets), flush=True)

    # 时间窗 / 日上限 / 休息日 检查（dry-run 也提示，但只拦截真实发送）
    window = throttle.SendWindowChecker(throttle_cfg.get("send_windows", ["09:00-18:00"]))
    daily_limit = int(throttle_cfg.get("daily_limit", 30) or 30)
    day_off = throttle.should_take_day_off(float(throttle_cfg.get("day_off_probability", 0.05) or 0))

    if not args.yes:
        print(json.dumps({
            "ok": True, "dry_run": True,
            "would_send": len(targets),
            "hint": "加 --yes 且处于发送时间窗内才会真正发送；日上限 %d；发送间隔 60-180s" % daily_limit,
            "send_window": window.next_window_info(),
        }, ensure_ascii=False, indent=2))
        return

    # 真实发送前置检查
    if not window.is_active():
        print(json.dumps({"error": f"不在发送时间窗内。{window.next_window_info()}"}, ensure_ascii=False))
        sys.exit(1)
    remaining = daily_limit - _read_send_count()
    if remaining <= 0:
        print(json.dumps({"error": f"已达今日发送上限 {daily_limit} 条。明天再来。"}, ensure_ascii=False))
        sys.exit(1)
    if day_off and not args.force:
        print(json.dumps({"error": "今日随机休息日（5% 反模式检测），跳过发送。加 --force 可强行发送。"}, ensure_ascii=False))
        sys.exit(1)

    port = common.get_shared_debug_port() or config.get("browser", {}).get("remote_debug_port", DEFAULT_PORT)
    # 【禁止脚本拉起浏览器】浏览器须用户亲手打开；未检测到调试端口时发提醒消息
    if not _port_alive(port):
        print(json.dumps({"error": _reminder(config, args.platform)}, ensure_ascii=False))
        sys.exit(1)
    try:
        p, browser = _attach_browser(port)
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        sys.exit(1)

    req_throttle = throttle.RequestThrottle(
        float(throttle_cfg.get("interval_min", 60) or 60),
        float(throttle_cfg.get("interval_max", 180) or 180),
    )
    backoff = throttle.ProgressiveBackoff()
    sent = failed = 0
    errors = []
    browse = bool(throttle_cfg.get("browse_before_greet", True))

    try:
        # 【优先走 CDP 代理通道】岗位猎手实测：Boss直聘对 Playwright 直连
        # 有检测（页面加载不稳定/会话列表不出现），而 Node CDP 代理（3456）稳定。
        cdp, cdp_err = _load_cdp_client()
        for idx, t in enumerate(targets):
            if idx > 0:
                req_throttle.wait()
            url = t.get("chat_url") or chat_url
            try:
                if cdp is not None:
                    _send_in_chat_cdp(cdp, url, t.get("greeting", ""), sel_cfg)
                else:
                    page = browser.contexts[0].new_page()
                    page.goto(url, timeout=30000, wait_until="domcontentloaded")
                    # 打招呼前先浏览岗位（真人节奏）
                    if browse:
                        dur = random.uniform(
                            float(throttle_cfg.get("browse_duration_min", 15) or 15),
                            float(throttle_cfg.get("browse_duration_max", 30) or 30),
                        )
                        time.sleep(dur)
                    ok, err_code = check_page_available(page)
                    if not ok:
                        raise RuntimeError(f"页面不可用: {err_code}")
                    _send_in_chat(page, t.get("greeting", ""), config, sel_cfg)
                time.sleep(2)
                req_throttle.mark()
                backoff.record_success()
                _update_greeting_and_status(t["id"], t.get("greeting", ""), "sent") if t.get("id") else None
                _record_send(1)
                sent += 1
            except Exception as e:
                backoff.record_error()
                failed += 1
                errors.append({"job_id": t.get("id"), "title": t.get("title", ""), "error": str(e)})
                if backoff.should_pause_long:
                    errors.append({"fatal": "连续 3 次发送失败，已停止（防风控）。"})
                    break
            finally:
                # 【安全】不主动关闭任何页面/标签：工具开的专属页留给用户自行处理
                pass
    finally:
        try:
            p.stop()  # 仅断开 Playwright 驱动连接，不触碰浏览器/标签
        except Exception:
            pass

    print(json.dumps({"ok": True, "sent": sent, "failed": failed, "errors": errors[:10]}, ensure_ascii=False, indent=2))


def _send_in_chat_cdp(cdp, chat_url, message, sel_cfg):
    """走 Node CDP 代理通道在 zhipin 聊天页发送消息（经实测打通）。

    流程（与岗位猎手 cdp_client 一致）：
      1. 新开标签到聊天页 → 等 .friend-content 会话列表出现
      2. 完整鼠标事件链点击第一个会话 → SPA 路由切详情 → 等 .chat-input 输入框
      3. cdp.type（CDP Input.insertText，trusted input）逐字输入
      4. 点 .btn-send → 校验输入框清空 = 发送成功
    """
    tid = cdp.new_tab(chat_url)
    if not tid:
        raise RuntimeError("CDP 代理新开标签失败")
    # 1) 等会话列表
    for _ in range(20):
        try:
            if cdp.eval_js(tid, "document.querySelectorAll('.friend-content').length > 0"):
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("聊天列表无会话（可能尚未有 HR 建立会话，或页面未加载）")
    # 2) 完整鼠标事件链点击会话
    cdp.eval_js(tid, """(() => {
        const el = document.querySelector('.friend-content');
        if (!el) return false;
        ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(t => {
            el.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, view: window}));
        });
        return true;
    })()""")
    # 3) 等输入框
    for _ in range(15):
        try:
            if cdp.eval_js(tid, "document.querySelector('.chat-input') || document.querySelector('[contenteditable=true]')"):
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("点击会话后未出现聊天输入框（.chat-input）")
    # 4) 聚焦 + trusted input 输入
    cdp.eval_js(tid, "(() => { const el = document.querySelector('.chat-input') || document.querySelector('[contenteditable=true]'); if (el) { el.focus(); el.click(); return true; } return false; })()")
    time.sleep(0.5)
    ok, err = cdp.type_text(tid, message, human=False)
    if not ok:
        raise RuntimeError(f"CDP 输入失败: {err}")
    time.sleep(0.5)
    # 5) 校验内容
    value = cdp.eval_js(tid, "(() => { const el = document.querySelector('.chat-input'); return el ? (el.textContent || '') : ''; })()") or ""
    if re.sub(r"\s+", "", value) != re.sub(r"\s+", "", message):
        raise RuntimeError(f"输入框内容不符（实际 {value[:30]!r}），发送中止")
    # 6) 点发送
    clicked = cdp.eval_js(tid, """(() => {
        const btn = document.querySelector('.btn-send');
        if (!btn || btn.disabled || btn.classList.contains('disabled')) return 'disabled';
        btn.click();
        return 'clicked';
    })()""")
    if clicked != "clicked":
        raise RuntimeError(f"发送按钮不可用: {clicked}")
    # 7) 等输入框清空 = 已发出
    for _ in range(8):
        time.sleep(1)
        v = cdp.eval_js(tid, "(() => { const el = document.querySelector('.chat-input'); return el ? (el.textContent || '') : ''; })()") or ""
        if not v.strip():
            return True
    raise RuntimeError("点击发送后输入框未清空，疑似发送失败")



def _send_in_chat(page, message, config, sel_cfg):
    """在已打开的 zhipin 聊天页发送一条消息（经实测打通）。

    实测要点（zhipin 新版聊天页）：
      - 聊天页 /web/geek/chat 默认只显示会话列表；必须点击会话（完整鼠标事件链
        pointerdown→mousedown→pointerup→mouseup→click，SPA 路由才切换详情）才会出现输入框。
      - 输入框是 contenteditable div（.chat-input），JS 赋值不触发 Vue，必须用 CDP trusted
        input（Input.insertText）；发送按钮 .btn-send，点击后输入框清空才算成功。
    无匹配会话（列表空）时抛错，避免"假成功"。
    """
    import re as _re

    def _eval(expr):
        try:
            return page.evaluate(expr)
        except Exception:
            return None

    # 1) 等待会话列表出现（Playwright 新页加载较慢，给足 20s）
    for _ in range(20):
        try:
            if page.evaluate("document.querySelectorAll('.friend-content').length > 0"):
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("聊天列表无会话（可能尚未有 HR 建立会话，或页面未加载）")

    # 2) 点击第一个会话（完整鼠标事件链触发 SPA 路由）
    _eval("""(() => {
        const el = document.querySelector('.friend-content');
        if (!el) return false;
        ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(t => {
            el.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, view: window}));
        });
        return true;
    })()""")
    # 3) 等待输入框出现
    for _ in range(15):
        try:
            if page.evaluate("document.querySelector('.chat-input') || document.querySelector('[contenteditable=true]')"):
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("点击会话后未出现聊天输入框（.chat-input）")

    # 4) 聚焦输入框，用 CDP trusted input 逐字输入（触发 Vue）
    _eval("(() => { const el = document.querySelector('.chat-input') || document.querySelector('[contenteditable=true]'); if (el) { el.focus(); el.click(); return true; } return false; })()")
    time.sleep(0.5)
    for ch in message:
        page.keyboard.insert_text(ch)  # Playwright 的 insert_text 走 CDP Input.insertText
        # 真人节奏：25-70ms/字符，标点 +70ms
        time.sleep(0.025 + 0.045 * (0.5 if _re.search(r"[，。！？,.!?;:：]", ch) else 0.1))
    time.sleep(0.5)

    # 5) 校验输入框内容
    value = _eval("(() => { const el = document.querySelector('.chat-input'); return el ? (el.textContent || '') : ''; })()") or ""
    if _re.sub(r"\s+", "", value) != _re.sub(r"\s+", "", message):
        raise RuntimeError(f"输入框内容不符（实际 {value[:30]!r}），发送中止")

    # 6) 点击发送按钮
    clicked = _eval("""(() => {
        const btn = document.querySelector('.btn-send');
        if (!btn || btn.disabled || btn.classList.contains('disabled')) return 'disabled';
        btn.click();
        return 'clicked';
    })()""")
    if clicked != "clicked":
        raise RuntimeError(f"发送按钮不可用: {clicked}")

    # 7) 等待发送完成（输入框清空 = 已发出）
    for _ in range(8):
        time.sleep(1)
        v = _eval("(() => { const el = document.querySelector('.chat-input'); return el ? (el.textContent || '') : ''; })()") or ""
        if not v.strip():
            return True
    raise RuntimeError("点击发送后输入框未清空，疑似发送失败")



def cmd_monitor(args):
    config = load_config()
    sel_cfg = (config.get("chat_selectors", {}) or {}).get(args.platform, {})
    chat_url = sel_cfg.get("chat_url", "")
    if not chat_url:
        print(json.dumps({"error": f"平台「{args.platform}」未配置 chat_url（无 IM 聊天能力）"}, ensure_ascii=False))
        sys.exit(1)
    port = common.get_shared_debug_port() or config.get("browser", {}).get("remote_debug_port", DEFAULT_PORT)
    # 【禁止脚本拉起浏览器】浏览器须用户亲手打开；未检测到调试端口时发提醒消息
    if not _port_alive(port):
        print(json.dumps({"error": _reminder(config, args.platform)}, ensure_ascii=False))
        sys.exit(1)

    # 【优先走 CDP 代理通道】岗位猎手实测：Playwright 直连在 zhipin 上页面跳转
    # 时 evaluate 会失败（Execution context destroyed）；CDP 代理（3456）稳定。
    cdp, cdp_err = _load_cdp_client()
    if cdp is None:
        print(json.dumps({"error": cdp_err}, ensure_ascii=False))
        sys.exit(1)

    try:
        health, herr = cdp.ensure_proxy()
        if herr:
            print(json.dumps({"error": herr}, ensure_ascii=False))
            sys.exit(1)
        tid = cdp.find_page("web/geek/chat")
        if tid:
            tid = tid["targetId"]
            cdp.navigate(tid, chat_url, wait_ready=True, timeout=30)
        else:
            tid = cdp.new_tab(chat_url)
        if not tid:
            print(json.dumps({"error": "CDP 代理打开聊天页失败"}, ensure_ascii=False))
            sys.exit(1)
        time.sleep(5)  # 放慢节奏，等列表渲染
        # 提取会话列表 + 意图分类
        items_js = """(() => {
            const nodes = document.querySelectorAll('li[role=listitem]');
            const out = [];
            for (const n of nodes) {
                const item = n.querySelector('.friend-content') || n;
                const nameEl = item.querySelector('.name-text');
                if (!nameEl) continue;
                const nameBox = item.querySelector('.name-box');
                const spans = nameBox ? nameBox.querySelectorAll('span') : [];
                const company = spans.length >= 2 ? (spans[1].textContent || '').trim() : '';
                const hrTitle = spans.length >= 3 ? (spans[spans.length - 1].textContent || '').trim() : '';
                const lastEl = item.querySelector('.last-msg-text');
                const lastMsg = lastEl ? (lastEl.textContent || '').trim() : '';
                const statusEl = item.querySelector('.message-status');
                const statusText = statusEl ? (statusEl.textContent || '').trim() : '';
                const isOur = statusText.indexOf('已读') >= 0 || statusText.indexOf('发送') >= 0 || statusText.indexOf('送达') >= 0;
                out.push({
                    hr_name: (nameEl.textContent || '').trim(),
                    company: company, hr_title: hrTitle,
                    last_msg_text: lastMsg.slice(0, 200),
                    is_our_message: !!isOur,
                    has_reply: !!lastMsg && !isOur
                });
            }
            return JSON.stringify(out);
        })()"""
        raw = cdp.eval_js(tid, items_js)
        all_items = []
        new_replies = []
        try:
            import json as _json
            for it in _json.loads(raw or "[]"):
                item = {
                    "hr_name": it.get("hr_name", ""),
                    "company": it.get("company", ""),
                    "hr_title": it.get("hr_title", ""),
                    "last_msg_text": it.get("last_msg_text", ""),
                    "is_our_message": bool(it.get("is_our_message")),
                }
                all_items.append(item)
                if item["last_msg_text"] and not item["is_our_message"]:
                    item["intent"] = monitor.classify_intent(item["last_msg_text"])
                    item["intent_label"] = {"resume": "要简历", "interview": "约面试",
                                            "rejection": "拒绝/不合适", "normal": "普通回复"}.get(item["intent"], item["intent"])
                    # AI 自动回复草稿（拒绝类不生成）
                    if item["intent"] in ("resume", "interview", "normal"):
                        item["auto_reply"] = monitor.generate_auto_reply(
                            [{"sender": "hr", "text": item.get("last_msg_text", "")}],
                            {"title": item.get("company", ""), "company": item.get("company", "")},
                            config,
                        )
                    new_replies.append(item)
        except Exception as e:
            print(json.dumps({"error": f"解析会话列表失败: {e}"}, ensure_ascii=False), flush=True)

        # 跟进提醒：已投递且无回复的 sent 岗位
        follow_ups = []
        try:
            jobs, _ = _read_jobs("sent", limit=100)
            for j in jobs or []:
                if monitor.check_follow_up(j):
                    follow_ups.append({"id": j.get("id"), "title": j.get("title", ""),
                                       "company": j.get("company", ""),
                                       "suggestion": "已投递多日无回复，可发送跟进消息"})
        except Exception:
            pass
        print(json.dumps({
            "ok": True, "platform": args.platform,
            "new_replies": new_replies, "scanned": len(all_items),
            "follow_ups": follow_ups,
            "hint": "外部按 monitor.interval 循环调用本命令即可实现持续监测；auto_reply 为 AI 草稿，发送前需人工确认",
        }, ensure_ascii=False, indent=2))
    finally:
        pass  # 仅读，不触碰浏览器/标签（CDP 代理连接由 ensure_proxy 管理）


def cmd_selftest(args):
    """无需浏览器/中台：招呼语归一化、自审解析、节流数值、打字节奏自检。"""
    results = []

    # 1) 招呼语归一化
    results.append(("normalize_fence", ai._normalize_greeting("```text\n你好，想了解一下岗位\n```") == "你好，想了解一下岗位"))
    results.append(("normalize_prefix", ai._normalize_greeting("招呼语：你好呀！") == "你好呀！"))
    results.append(("normalize_reject", ai._normalize_greeting("抱歉，我无法生成") is None))
    results.append(("normalize_json", ai._normalize_greeting('{"greeting": "你好！"}') == "你好！"))

    # 2) 自审解析
    r = ai._parse_review('xxx {"naturalness": 8, "relevance": 7, "differentiation": 6, "avg": 7.0, "critique": "更自然"} yyy')
    results.append(("review_parse", r is not None and r["avg"] == 7.0))
    results.append(("review_bad", ai._parse_review("无JSON") is None))

    # 3) 节流数值
    rt = throttle.RequestThrottle(60, 180)
    results.append(("throttle_interval", 60 <= (rt._delay_min + rt._delay_max) / 2 <= 180))
    results.append(("window_check", throttle.SendWindowChecker(["00:00-23:59"]).is_active() is True))
    backoff = throttle.ProgressiveBackoff()
    results.append(("backoff_60", backoff.record_error() == 60.0))
    results.append(("backoff_120", backoff.record_error() == 120.0))
    results.append(("backoff_1800", backoff.record_error() == 1800.0 and backoff.should_pause_long))

    # 4) 打字节奏
    results.append(("type_delay_range", 25 <= min(typ.char_delay_ms("a") for _ in range(200)) <= 70))
    results.append(("punct_delay", min(typ.char_delay_ms("。") for _ in range(200)) >= 70))

    # 5) 简历请求卡片识别 + tailor_resume 入口
    results.append((
        "card_intent",
        monitor.classify_intent("我想要一份您的附件简历，您是否同意") == "resume_request_card",
    ))
    # 调 tailor_resume（无 JD 时应回退基础版，不崩）
    try:
        import io, argparse as _ap
        ns = _ap.Namespace(
            platform="zhipin", job_id="", jd_file="", jd_text="",
            out_docx=os.path.join(SKILL_ROOT, "data", "selftest_tailored.docx"),
            out_report=os.path.join(SKILL_ROOT, "data", "selftest_tailored_diag.md"),
            no_llm=True, no_tailor=True,
        )
        old_stdout = sys.stdout
        buf = io.StringIO()
        sys.stdout = buf
        try:
            cmd_tailor_resume(ns)
        except SystemExit:
            pass
        finally:
            sys.stdout = old_stdout
        out = buf.getvalue()
        results.append(("tailor_no_jd_fallback", "ok" in out.lower() or "no_tailor" in out))
    except Exception as e:
        results.append(("tailor_no_jd_fallback", False))

    # 6) tailor_resume 增强：JD 人话化(启发式降级) + 防虚构改写拦截（不依赖 token）
    try:
        tailor_dir = os.path.dirname(os.path.abspath(_find_tailor_script() or ""))
        if tailor_dir and os.path.isdir(tailor_dir):
            sys.path.insert(0, tailor_dir)
            import tailor_resume as _tr  # 简历写手/scripts
            hz = _tr.humanize_jd("岗位：AI后端实习生\n职责：负责推荐系统开发，用 python + pytorch 训练模型，docker 部署",
                                 force_heuristic=True)
            results.append(("tailor_humanize_fallback",
                            bool(hz and hz.get("plain_summary") and "pytorch" in str(hz.get("plain_summary", "")))))
            # 防虚构拦截：改写文本引入原简历没有的技术词 → 必须被 _looks_new_tech 检出
            got = _tr._looks_new_tech("使用 docker 完成容器化部署，准确率提升 20%",
                                      "python pytorch 模型训练 准确率提升 20%")
            results.append(("tailor_rewrite_guard", any("docker" in str(x) for x in got)))
            # 占位放行：人工确认并入的 bullet_template 里出现新词应能通过 confirmed 放行
            base = {"姓名": "测试", "求职意向": "", "sections": [{"title": "项目经历", "lines": ["· python 项目"]}]}
            new = {"姓名": "测试", "求职意向": "", "sections": [{"title": "项目经历", "lines": ["· python 项目", "· 使用 docker 完成小项目"]}]}
            p1, _ = _tr.validate_no_fabrication(base, new)
            p2, _ = _tr.validate_no_fabrication(base, new, confirmed_texts=["使用 docker 完成小项目"])
            results.append(("tailor_confirmed_add_pass", (p1 is False) and p2 is True))
        else:
            results.append(("tailor_humanize_fallback", False))
            results.append(("tailor_rewrite_guard", False))
            results.append(("tailor_confirmed_add_pass", False))
    except Exception as e:
        results.append(("tailor_humanize_fallback", False))
        results.append(("tailor_rewrite_guard", False))
        results.append(("tailor_confirmed_add_pass", False))

    ok = all(flag for _, flag in results)
    for name, flag in results:
        print(f"  [{'PASS' if flag else 'FAIL'}] {name}")
    print(json.dumps({"selftest": "PASS" if ok else "FAIL", "checks": len(results)}, ensure_ascii=False))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description="聊天小能手 - AI 招呼 + 真人节奏发送 + 回复监测")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("greet")
    g.add_argument("-p", "--platform", default="zhipin")
    g.add_argument("--ids", default="", help="指定岗位 id（逗号分隔）")
    g.add_argument("--limit", type=int, default=20)
    g.set_defaults(func=cmd_greet)

    r = sub.add_parser("review")
    r.add_argument("--text", required=True)
    r.set_defaults(func=cmd_review)

    s = sub.add_parser("send")
    s.add_argument("-p", "--platform", default="zhipin")
    s.add_argument("--job-id", default="")
    s.add_argument("--ids", default="", help="指定要发送的岗位 id（逗号分隔）；不指定则列出候选让你选")
    s.add_argument("--text", default="")
    s.add_argument("--yes", action="store_true", help="确认真实发送（默认 dry-run）")
    s.add_argument("--force", action="store_true", help="跳过随机休息日检查")
    s.set_defaults(func=cmd_send)

    m = sub.add_parser("monitor")
    m.add_argument("-p", "--platform", default="zhipin")
    m.set_defaults(func=cmd_monitor)

    sr = sub.add_parser("send_resume")
    sr.add_argument("-p", "--platform", default="zhipin", help="目标平台（仅用作标记，不点同意按钮）")
    sr.add_argument("--job-id", default="", help="jobs.db 中的岗位 id（强烈建议提供，用于在输出中标注岗位上下文）")
    sr.add_argument("--out", default="", help="输出 docx 路径（默认 data/tailored_resume_<job_id>.docx）")
    sr.set_defaults(func=cmd_send_resume)

    tr = sub.add_parser("tailor_resume")
    tr.add_argument("-p", "--platform", default="zhipin", help="目标平台（仅用作标记，不点同意不自动上传）")
    tr.add_argument("--job-id", default="", help="jobs.db 中的岗位 id（强烈建议提供，自动从已 enrich 的 jd 字段读取）")
    tr.add_argument("--jd-file", default="", help="JD 文本文件路径（覆盖 --job-id 抓的 JD）")
    tr.add_argument("--jd-text", default="", help="JD 文本（直接给字符串）")
    tr.add_argument("--out-docx", default="", help="输出定制 docx 路径（默认 data/tailored_resume_<job_id>.docx）")
    tr.add_argument("--out-report", default="", help="输出诊断报告 md 路径（默认同目录 <out>_diagnosis.md）")
    tr.add_argument("--no-llm", action="store_true", help="强制走启发式（不调中台）")
    tr.add_argument("--no-humanize", action="store_true", help="跳过 JD 人话化解读")
    tr.add_argument("--rewrite-min-score", type=float, default=None,
                    help="贴合度≥该分数的 bullet 才改写落回（默认 0.30）")
    tr.add_argument("--add-confirmed", default="",
                    help="批量并入已确认的缺口建议 id（逗号分隔，对应第一轮输出的 gap_suggestions 编号；两轮 HITL 用）")
    tr.add_argument("--no-tailor", action="store_true", help="跳过 JD 定制，走基础版（与 send_resume 等价）")
    tr.set_defaults(func=cmd_tailor_resume)

    t = sub.add_parser("selftest")
    t.set_defaults(func=cmd_selftest)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    # 统一工作目录为技能根：使 config 相对路径（resume_path=../岗位猎手/... 等）与
    # SKILL.md「工作目录：skills/聊天小能手/」约定一致，从任意目录运行都连贯。
    try:
        os.chdir(SKILL_ROOT)
    except OSError:
        pass
    main()
