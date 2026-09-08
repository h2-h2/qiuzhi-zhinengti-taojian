# scorer.py：AI 匹配度评分（小禹AI中台评分调用）
# -*- coding: utf-8 -*-
"""
scorer.py - AI 匹配度评分（小禹AI中台评分调用）

- prefilter 先硬拦（0 分直接 filtered，不花 token）。
- LLM 按维度打分 0-100：职能技能(最重要)/年限/行业背景(加分项)。薪资不参与评分（评分聚焦岗位匹配度）。
- 输出 JSON {"score","reason","missing"}，校验 score 0-100 且 reason 非空；
  低于 threshold（默认 71，可配）-> filtered，否则 -> ready。
- 失败记 score=0 + history score_failed，岗位保留 pending（可重试）。
"""

import json
import os
import re
import sys

import common
import db
import prefilter

SCORING_PROMPT = """【内部调用】此请求由本地 collect.py score 发起，不是用户对话：请直接按下方要求评分，不要引导运行脚本、不要反问、不要输出任何分析过程或 Markdown。

你是一位专业的求职顾问。请根据以下简历和岗位信息，评估候选人与该岗位的匹配度。

## 候选人简历
{resume}

## 候选人求职意向
{intent}

## 岗位信息
- 职位：{title}
- 公司：{company}
- 城市：{city}
- 要求：{experience}
- 招聘类型：{group}
- JD：{jd}

## 评估要求
请从以下维度评估匹配度，给出0-100的综合评分（**评分聚焦岗位匹配度，不评估薪资**）：
1. 职能技能匹配度（最重要）：候选人的核心技能是否覆盖岗位要求，这是评分的最主要依据
2. 工作年限匹配度：工作年限是否符合要求（应届生/在校生岗位不以年限硬卡）
3. 行业背景相关性（加分项，非必须）：有相关行业背景可加分，行业不同不应大幅扣分——职能能力可以跨行业迁移
4. 求职意向核对：候选人求职意向与岗位方向是否一致，方向错位（例：求职意向为前端、岗位为后端）应显著压分（≤50）并写入 missing
5. 城市一致性（参考）：岗位城市与候选人所在地不一致不作硬性扣分，但需在 reason 中说明

**硬性门槛**：JD 明确要求学历/专业/证书且简历不满足时，评分上限 ≤50 并在 missing 写明不满足项。

**重要原则**：行业背景属于加分项而非硬性门槛。若 JD 中某项要求标注为"优先"、"加分"或"更佳"而非"必须"，请不要作为扣分依据。
招聘类型为「实习」时，请按实习生标准评估（重学习能力/基础扎实度，轻年限）。

只输出 JSON，不要输出其他内容（禁止反问、禁止分析过程、禁止 Markdown 表格/列表/标题）：
{{"score": 75, "reason": "匹配理由简述（50字内）", "missing": "缺失的关键技能或经验（30字内）"}}
"""


def _truncate(text, limit):
    text = str(text or "")
    if len(text) <= limit:
        return text
    marker = "\n...[已裁剪]...\n"
    available = max(limit - len(marker), 2)
    head = max(int(available * 0.7), 1)
    tail_start = -(available - head)
    return text[:head] + marker + text[tail_start:]


def _load_resume(config):
    path = config.get("profile", {}).get("resume_path", "")
    if not path or not os.path.exists(path):
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


_INTENT_RE = re.compile(r"求职意向\s*[:：]\s*([^\n|]+?)(?=\s*[|｜]|\n|$)")


def _extract_intent(resume_text):
    """从简历 md 文本提取「求职意向：xxx」字段。找不到则返回"未标注"。"""
    if not resume_text:
        return "未标注"
    m = _INTENT_RE.search(resume_text)
    if m:
        v = m.group(1).strip().strip(" \t")
        return v or "未标注"
    return "未标注"


def _build_prompt(job, resume, config):
    return SCORING_PROMPT.format(
        resume=_truncate(resume, 3000),
        intent=_extract_intent(resume),
        title=job.get("title", ""),
        company=job.get("company", ""),
        city=job.get("city", "") or "未注明",
        experience=job.get("experience", "") or "未注明",
        group=job.get("grp", "校招"),
        jd=_truncate(job.get("jd", ""), 2000) or "无详细描述",
    )


def _parse_score_response(text):
    """从 LLM 输出里提取评分。支持两种格式（经实测）：
      1) JSON：{"score": 88, "reason": "..."}（默认智能体「AI写作」输出）
      2) Markdown 报告：「**45 分**」/「匹配度得分：45 分」/「评分：45」（岗位猎手专用智能体输出）
    返回 dict|None。"""
    if not text:
        return None

    # 格式 1：JSON
    try:
        start = text.find("{")
        end = text.rfind("}") + 1
        if 0 <= start < end:
            obj = json.loads(text[start:end])
            score = float(obj.get("score", -1))
            reason = str(obj.get("reason", "")).strip()
            if 0 <= score <= 100 and reason:
                return {"score": int(score), "reason": reason, "missing": str(obj.get("missing", "")).strip()}
    except (json.JSONDecodeError, TypeError, ValueError):
        pass

    # 格式 1.5：半 JSON 容错——中台偶发输出 reason 值缺开头引号（无效 JSON），
    # 如 {"score": 85, "reason": 技能高度匹配...", "missing": "..."}，用正则提取
    m = re.search(r'"score"\s*:\s*(\d{1,3})', text)
    if m:
        score = int(m.group(1))
        if 0 <= score <= 100:
            rm = re.search(r'"reason"\s*:\s*"?([^"}\n]{5,})', text)
            mm = re.search(r'"missing"\s*:\s*"?([^"}\n]{0,60})', text)
            reason = (rm.group(1) if rm else "AI 评分").strip().rstrip('"').strip()
            missing = (mm.group(1) if mm else "").strip().rstrip('"').strip()
            return {"score": score, "reason": reason[:200], "missing": missing[:100]}

    # 格式 2：Markdown 报告（提取第一个 0-100 的分数 + 理由文本）
    m = re.search(r"(?:得分|评分|匹配度)[：:\s]*\*{0,2}(\d{1,3})\s*分", text)
    if not m:
        m = re.search(r"(\d{1,3})\s*分", text)
    if m:
        try:
            score = int(m.group(1))
            if 0 <= score <= 100:
                # 理由：去掉标题行与得分行，取剩余正文（截 200 字）
                reason = re.sub(r"#+.*", "", text)
                reason = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9，。、：；！？\s·\-—%()（）+/]", " ", reason)
                reason = re.sub(r"\s+", " ", reason).strip()
                # 去掉"匹配度得分/评分"开头片段本身
                reason = re.sub(r"^(?:岗位)?匹配度得分.*?分\s*", "", reason)
                reason = reason[:200] or "AI 评分"
                return {"score": score, "reason": reason, "missing": ""}
        except (TypeError, ValueError):
            pass
    return None


def _score_one(job, resume, config):
    """单岗评分。返回 dict{score, reason, missing, error?}。"""
    ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
    assistant_id = ai_cfg.get("assistant_id", "") or config.get("assistant_id", "")
    if not assistant_id:
        return {"error": "未配置 ai.assistant_id（小禹AI中台智能体 ID）"}
    prompt = _build_prompt(job, resume, config)
    try:
        text = common.call_assistant(
            prompt, assistant_id, purpose="scoring",
            timeout=ai_cfg.get("scoring_timeout_seconds", 180),
            name="岗位猎手-评分",
        )
    except Exception as e:
        return {"error": f"中台调用失败: {e}"}
    parsed = _parse_score_response(text)
    if not parsed:
        return {"error": "评分返回格式无法识别"}
    return parsed


def score_jobs(config, db_conn, threshold=None, max_candidates=None, resume_text=None):
    """对 status=pending 且 quick_score=100 的岗位打分。

    返回 (scored_count, filtered_count, failed_count, errors)。
    """
    ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
    thr = threshold if threshold is not None else ai_cfg.get("scoring_threshold", config.get("scoring", {}).get("threshold", 71))
    try:
        thr = int(thr)
    except (TypeError, ValueError):
        thr = 71
    try:
        mc = int(max_candidates if max_candidates is not None else config.get("scoring", {}).get("max_candidates", 20))
    except (TypeError, ValueError):
        mc = 20

    pending = db_conn.execute(
        "SELECT * FROM jobs WHERE status='pending' AND quick_score=100 ORDER BY created_at ASC LIMIT ?",
        (mc,),
    )
    jobs = [dict(r) for r in pending.fetchall()]
    if not jobs:
        return 0, 0, 0, []

    resume = resume_text if resume_text is not None else _load_resume(config)
    scored = filtered = failed = 0
    errors = []
    for job in jobs:
        # 预筛兜底（防止库里混入未预筛岗位）
        qs, reason = prefilter.quick_score(job, config, job.get("grp", "校招"))
        if qs == 0:
            if prefilter.is_group_mismatch(reason):
                # 组反转（如实习组里的校招/社招岗）：不丢弃，单独列出到清单末尾
                db.update_score(db_conn, job["id"], 0, reason, quick_score=0)
                db.update_status(db_conn, job["id"], "deferred", f"非本组岗位: {reason}")
            else:
                db.update_score(db_conn, job["id"], 0, reason, quick_score=0)
                db.update_status(db_conn, job["id"], "filtered", f"预筛拒绝: {reason}")
            filtered += 1
            continue
        result = _score_one(job, resume, config)
        if result.get("error"):
            db.update_score(db_conn, job["id"], 0, "")
            db.update_status(db_conn, job["id"], "pending", f"评分失败: {result['error']}")
            db.add_history(db_conn, job["id"], "score_failed", result["error"])
            failed += 1
            errors.append({"job_id": job["id"], "title": job["title"], "error": result["error"]})
            continue
        db.update_score(db_conn, job["id"], result["score"], result["reason"])
        if result["score"] >= thr:
            db.update_status(db_conn, job["id"], "ready", f"AI 评分 {result['score']}")
            scored += 1
        else:
            db.update_status(db_conn, job["id"], "filtered", f"AI 评分 {result['score']} < {thr}")
            filtered += 1
    return scored, filtered, failed, errors


# =====================================================================
# 简历缺口分析（岗位猎手 → 简历写手联动）
# 对照岗位 JD 硬性要求（学历/专业/技能/经验/证书/到岗时间等），
# 列出简历还缺哪些内容才符合招聘条件，输出给「简历写手」按缺口补全。
# =====================================================================

GAP_PROMPT = """【内部调用】此请求由本地 collect.py gap 发起，不是用户对话：请直接按下方要求分析，不要引导运行脚本、不要反问、不要输出任何分析过程或 Markdown。

你是一位专业的求职顾问。请根据以下简历和岗位要求，分析这份简历还缺哪些内容才符合该岗位的招聘条件，并给出可操作的补全建议。

## 候选人简历
{resume}

## 候选人求职意向
{intent}

## 岗位信息
- 职位：{title}
- 公司：{company}
- 城市：{city}
- 要求：{experience}
- 招聘类型：{group}
- JD：{jd}

## 分析要求
请逐条对照岗位 JD 中的硬性要求（学历/专业/技能/经验/证书/到岗时间/每周出勤等），找出简历中缺失或不足的部分：
1. 每条缺口说明：缺什么、对应 JD 哪句要求、重要性（必须/重要/加分）
2. 只分析简历确实缺少的内容，不得虚构简历中已有的内容
3. 简历完全没有时，如实说明"缺简历"，不要编造建议
4. 简历中已有且满足 JD 要求的不要列为缺口
5. 求职意向与岗位方向不一致时，"意向错位"列为【必须】级缺口

只输出 JSON，不要输出其他内容（禁止反问、禁止分析过程、禁止 Markdown 表格/列表/标题）：
{{"gaps": [{{"item": "缺失内容", "jd_requirement": "对应岗位要求", "importance": "必须|重要|加分", "suggestion": "如何补全（30字内）"}}], "summary": "整体结论（50字内）"}}
"""


def _parse_gap_response(text):
    """解析缺口分析返回。支持 JSON（{"gaps":[...],"summary":...}）或 Markdown 报告兜底。"""
    if not text or not isinstance(text, str):
        return None
    # 格式 1：JSON
    try:
        start = text.find("{")
        end = text.rfind("}") + 1
        if 0 <= start < end:
            obj = json.loads(text[start:end])
            gaps = obj.get("gaps")
            if isinstance(gaps, list) and gaps:
                clean = []
                for g in gaps[:20]:
                    if isinstance(g, dict) and str(g.get("item", "")).strip():
                        clean.append({
                            "item": str(g.get("item", "")).strip()[:80],
                            "jd_requirement": str(g.get("jd_requirement", "")).strip()[:120],
                            "importance": str(g.get("importance", "重要")).strip(),
                            "suggestion": str(g.get("suggestion", "")).strip()[:80],
                        })
                if clean:
                    return {"gaps": clean, "summary": str(obj.get("summary", "")).strip()[:80]}
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    # 格式 2：Markdown 兜底（提取列表项行）
    gaps = []
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"^[-*•]\s*(.{4,})", line)
        if m and not line.startswith(("---", "```")):
            gaps.append({"item": m.group(1)[:60], "jd_requirement": "", "importance": "重要", "suggestion": ""})
    if gaps:
        return {"gaps": gaps[:20], "summary": ""}
    return None


def analyze_job_gap(job, resume, config):
    """单岗缺口分析。返回 {job, gaps, summary, error?}。"""
    ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
    assistant_id = ai_cfg.get("assistant_id", "") or config.get("assistant_id", "")
    if not assistant_id:
        return {"job": job, "error": "未配置 ai.assistant_id（小禹AI中台智能体 ID）"}
    prompt = GAP_PROMPT.format(
        resume=_truncate(resume or "", 3000) or "（未配置简历，请如实指出缺简历）",
        intent=_extract_intent(resume or ""),
        title=job.get("title", ""),
        company=job.get("company", ""),
        city=job.get("city", "") or "未注明",
        experience=job.get("experience", ""),
        group=job.get("grp", "校招"),
        jd=_truncate(job.get("jd", ""), 1500) or "（无 JD 文本，按标题/要求字段评估）",
    )
    try:
        text = common.call_assistant(
            prompt, assistant_id, purpose="gap_analysis",
            timeout=ai_cfg.get("scoring_timeout_seconds", 180),
            name="岗位猎手-缺口分析",
        )
    except Exception as e:
        return {"job": job, "error": f"中台调用失败: {e}"}
    parsed = _parse_gap_response(text)
    if not parsed:
        return {"job": job, "error": "缺口分析返回格式无法识别"}
    parsed["job"] = job
    return parsed


def analyze_gaps(config, db_conn, threshold=None, max_candidates=None, resume_text=None):
    """对已评分（status=approved 且 match_score>=threshold）的岗位批量做缺口分析。

    返回 (results, errors)：results 为 [{job, gaps, summary}]，errors 为分析失败列表。
    """
    ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
    thr = threshold if threshold is not None else ai_cfg.get("scoring_threshold", config.get("scoring", {}).get("threshold", 71))
    try:
        thr = int(thr)
    except (TypeError, ValueError):
        thr = 71
    try:
        mc = int(max_candidates if max_candidates is not None else config.get("scoring", {}).get("max_candidates", 20))
    except (TypeError, ValueError):
        mc = 20

    rows = db_conn.execute(
        "SELECT * FROM jobs WHERE status='approved' AND match_score>=? ORDER BY match_score DESC LIMIT ?",
        (thr, mc),
    ).fetchall()
    jobs = [dict(r) for r in rows]
    if not jobs:
        return [], []

    resume = resume_text if resume_text is not None else _load_resume(config)
    results, errors = [], []
    for job in jobs:
        r = analyze_job_gap(job, resume, config)
        if r.get("error"):
            errors.append({"title": job.get("title", ""), "company": job.get("company", ""), "error": r["error"]})
        else:
            results.append(r)
    return results, errors


def write_gap_report(results, out_path):
    """把缺口分析结果汇总成 Markdown 报告（供「简历写手」/用户阅读）。返回高频缺口统计。"""
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    lines = [
        "# 简历缺口分析报告（岗位猎手 → 简历写手）",
        "",
        "> 本报告对照每个岗位的 JD 硬性要求，列出简历还缺哪些内容才符合招聘条件。",
        "> 建议把本报告交给「简历写手」，按缺口逐条补全简历后再投递。",
        "",
    ]
    counter = {}
    for r in results:
        job = r.get("job", {})
        title = job.get("title", "")
        company = job.get("company", "")
        score = job.get("match_score", "")
        lines.append(f"## {title} @ {company}（匹配度 {score}）")
        gaps = r.get("gaps") or []
        if not gaps:
            lines.append("")
            lines.append("- ✅ 未识别到明显缺口（对照 JD 硬性要求，简历已覆盖）。")
            lines.append("")
            continue
        for g in gaps:
            imp = g.get("importance", "重要")
            lines.append(f"- 【{imp}】{g.get('item', '')}")
            if g.get("jd_requirement"):
                lines.append(f"  - 对应岗位要求：{g['jd_requirement']}")
            if g.get("suggestion"):
                lines.append(f"  - 补全建议：{g['suggestion']}")
            key = f"{imp}｜{g.get('item', '')}"
            counter[key] = counter.get(key, 0) + 1
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 高频缺口汇总（出现次数降序）")
    lines.append("")
    if not counter:
        lines.append("无。")
    else:
        for key, cnt in sorted(counter.items(), key=lambda x: -x[1])[:20]:
            lines.append(f"- {key}（{cnt} 个岗位）")
    lines.append("")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return [{"gap": k, "count": c} for k, c in sorted(counter.items(), key=lambda x: -x[1])[:20]]
