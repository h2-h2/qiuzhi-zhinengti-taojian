# confirm.py：人工确认投递（同款确认 gate，纯控制台实现，零三方依赖）
# -*- coding: utf-8 -*-
"""
confirm.py - 人工确认投递（同款确认 gate，纯控制台实现，零三方依赖）

流程：status=ready 且 greeting 为空的岗位 -> Rich 风格摘要表 -> 顶层 a(全批)/s(逐个)/q(退出)
逐个：y=approved / n=skipped / e=编辑招呼语后 approved / q=中断（default=y）
确认后 status->approved，供「聊天小能手」greet 取用。

安全：本模块只是"确认 gate"，**绝不**真正投递；投递动作在聊天小能手 send 里默认 dry-run。
"""

import sys

import db


def _print_job_row(i, j):
    score = j.get("score", 0)
    tag = "OK " if score >= 80 else ("-- " if score >= 60 else "!! ")
    print(
        f"  [{tag}] {i:02d} {j.get('grp','')} {j.get('source','')} | "
        f"{j.get('title','')} @ {j.get('company','')} | {j.get('salary','面议')} | "
        f"match {j.get('match_score',0):.0f} / AI {score:.0f}"
    )
    reason = j.get("score_reason", "")
    if reason:
        print(f"        理由: {reason[:60]}")


def confirm_jobs(db_conn, config=None):
    """对 ready 岗位做人工确认。返回 {approved, skipped, aborted}。"""
    jobs = db.get_jobs(db_conn, status="ready")
    if not jobs:
        print(json_dump({"error": "没有 ready 状态的岗位。请先运行 scrape/prefilter/score。"}))
        return {"approved": 0, "skipped": 0, "aborted": True}

    print(f"\n共 {len(jobs)} 个岗位待确认（投递前必经人工 gate，默认不自动投递）：\n")
    approved = skipped = 0
    aborted = False

    action = _ask("顶层操作 [a=全批 / s=逐个确认 / q=退出] ? ", default="s")
    if action == "q":
        aborted = True
    elif action == "a":
        for j in jobs:
            db.update_status(db_conn, j["id"], "approved", "人工全批确认")
            approved += 1
    else:
        for i, j in enumerate(jobs, 1):
            _print_job_row(i, j)
            choice = _ask("  [y=批准投递 / n=跳过 / e=编辑招呼语后批准 / q=中断] (y) ? ", default="y")
            if choice == "q":
                aborted = True
                break
            if choice == "n":
                db.update_status(db_conn, j["id"], "skipped", "人工跳过")
                skipped += 1
            elif choice == "e":
                greeting = _ask("  编辑招呼语（留空=不编辑）: ", default="")
                if greeting.strip():
                    db.update_greeting(db_conn, j["id"], greeting.strip())
                db.update_status(db_conn, j["id"], "approved", "人工确认（含招呼语编辑）")
                approved += 1
            else:
                db.update_status(db_conn, j["id"], "approved", "人工确认")
                approved += 1

    summary = {"approved": approved, "skipped": skipped, "aborted": aborted}
    print(json_dump(summary))
    return summary


def _ask(prompt, default=""):
    """带默认值的控制台输入（Windows 下 UTF-8 安全）。"""
    try:
        raw = input(prompt)
    except (EOFError, KeyboardInterrupt):
        return default
    raw = (raw or "").strip().lower()
    return raw if raw else default


def json_dump(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)
