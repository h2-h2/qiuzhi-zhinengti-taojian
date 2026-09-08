# export.py：投递清单导出（排序规则与 JobHunterCollector/sort_delivery.py 对齐）
# -*- coding: utf-8 -*-
"""
export.py - 投递清单导出（排序规则与 JobHunterCollector/sort_delivery.py 对齐）

排序：校招 -> 实习 -> 社招；组内 粤就业 -> 国家24365 -> Boss直聘；
      同组同平台 匹配度降序；匹配度相同 按发布时间最新在前；**全局连续编号**。
"""

import json
import os
import time

# 排序表（与既有测试一致）
SRC_ORDER = {"yuejiuye": 0, "ncss24365": 1, "zhipin": 2}
GRP_ORDER = {"校招": 0, "实习": 1, "社招": 2}
# deferred（非本组岗位）单独列出到清单末尾，不参与主分组排序
_DEFERRED_GROUP = "非本组(参考)"


def _primary_key(r):
    grp = r.get("group") or r.get("grp", "")
    if (r.get("status") == "deferred") or grp == _DEFERRED_GROUP:
        # 末尾组：组内按来源 -> 匹配度降序
        return (10, SRC_ORDER.get(r.get("source"), 9), -float(r.get("match_score", 0) or 0))
    return (
        GRP_ORDER.get(grp, 9),
        SRC_ORDER.get(r.get("source"), 9),
        -float(r.get("match_score", 0) or 0),
    )


def _published_key(r):
    """二级键：YYYY-MM-DD 降序、空值排最后（配合稳定排序实现组内时间最新在前）。"""
    return r.get("published_at") or ""


def _ordered(items):
    """两趟稳定排序：先按二级键（发布时间最新在前），再按主键（组->平台->匹配度降序）。
    稳定排序保证：主键相同者保留二级键顺序。"""
    by_pub = sorted(items, key=_published_key, reverse=True)
    return sorted(by_pub, key=_primary_key)


def export_list(items, out_path, fmt="json"):
    """导出投递清单。fmt: json | md | csv。返回 payload。"""
    ordered = _ordered(items)
    rows = []
    for i, r in enumerate(ordered, 1):
        grp = r.get("group") or r.get("grp", "")
        if (r.get("status") == "deferred") or grp == _DEFERRED_GROUP:
            grp = _DEFERRED_GROUP
        rows.append({
            "no": i,
            "title": r.get("title", ""),
            "company": r.get("company", ""),
            "salary": r.get("salary", ""),
            "group": grp,
            "source": r.get("source", ""),
            "match_score": r.get("match_score", 0),
            "ai_score": r.get("score", 0),
            "published_at": r.get("published_at", ""),
            "url": r.get("url", ""),
            "status": r.get("status", ""),
        })

    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(rows),
        "items": rows,
    }

    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    if fmt == "json":
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    elif fmt == "md":
        lines = ["| # | 组 | 平台 | 岗位 | 公司 | 薪资 | 匹配 | AI | 发布 |",
                 "|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            lines.append(
                f"| {r['no']:02d} | {r['group']} | {r['source']} | {r['title']} | {r['company']} | "
                f"{r['salary']} | {r['match_score']:.0f} | {r['ai_score']:.0f} | {r['published_at']} |"
            )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    elif fmt == "csv":
        import csv
        with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["no"])
            w.writeheader()
            for r in rows:
                w.writerow(r)
    else:
        raise ValueError(f"未知格式: {fmt}")

    # 人类可读分组预览
    print("[INFO] 排序后分组预览：", flush=True)
    cur = None
    for i, r in enumerate(rows, 1):
        if r["group"] != cur:
            cur = r["group"]
            print(f"  【{cur}】", flush=True)
        print(f"  {i:02d}  {r['source']}  {r['title']}  match {r['match_score']:.0f}  AI {r['ai_score']:.0f}  {r['published_at']}", flush=True)
    return payload


def export_from_db(db_conn, out_path, fmt="json", statuses=("ready", "approved", "sent", "replied", "deferred")):
    """从库里导出已进入流程的岗位清单。

    statuses 默认含 deferred（非本组岗位，单独列出到清单末尾）。
    排序与预览分组在 export_list / _ordered 内完成。
    """
    from db import get_jobs
    items = []
    for st in statuses:
        items.extend(get_jobs(db_conn, status=st))
    # 去重（按 id）
    seen, uniq = set(), []
    for it in items:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        uniq.append(it)
    return export_list(uniq, out_path, fmt=fmt)
