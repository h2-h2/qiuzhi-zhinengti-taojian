# ai.py：招呼语生成 + 自审（同款机制，AI 后端 = 小禹AI中台）
# -*- coding: utf-8 -*-
"""
ai.py - 招呼语生成 + 自审（同款机制，AI 后端 = 小禹AI中台）

- generate_greeting(job, resume_summary, config, critique="")：生成 50-150 字招呼语；
  要求：自然像真人 IM、突出 1-2 个匹配点、差异化开头、禁捏造经历、禁把 JD 当自己经历。
- review_greeting(greeting, job, config)：自审"自然度/相关性/差异化"各 1-10，
  avg >= threshold(默认 7.0) 通过；critique 回填重生成，max_iterations=2。
- generate_greetings(config, jobs)：批量生成（供 greet 命令调用）。
"""

import json
import re

import common

GREETING_PROMPT = """你是一位求职者，需要在招聘平台上给HR发送打招呼消息。请根据以下信息生成一条个性化、自然的招呼语。

## 我的背景
{resume_summary}

## 目标岗位
- 职位：{title}
- 公司：{company}
- 薪资：{salary}
- 岗位要求摘要：{jd_summary}
- 匹配分析：{match_reason}

## 额外亮点（适时融入，不要生硬罗列）
{extra_highlights}

## 简历可用的量化成果（硬性白名单，只能逐字使用这些数字）
{perf_hint}

## 要求
1. 字数控制在50-150字
2. 风格自然，像真人发的IM消息，不要太正式
3. 突出1-2个最匹配的优势
4. 表达对岗位的兴趣，但不要谄媚
5. 不要用"您好，我是xxx"这种模板开头，要有差异化
6. 适配手机端阅读
7. 【严禁】不得捏造我没有的经历、头衔或身份，只能使用"我的背景"中明确提到的信息
8. 【严禁】不得把岗位JD中的描述（如公司头衔、项目名）当作我的经历来写
9. 严格使用"我的背景"中的原文描述，不得改写或美化
10. 【逐字引用】招呼语中出现的项目名称、数字成果、公司名必须逐字引用"我的背景"原文，不得替换、不得改写数字
11. 【安全红线】不得包含个人隐私（身份证号/电话/家庭住址等敏感信息）
{critique_section}
12. 【输出格式】直接输出招呼语正文即可：**不要自我介绍**（不要说"我是/你好我是xxx"）、不要分析过程、
    不要 Markdown 标题/引用块/列表；若确需附带说明，请将说明放在招呼语之后，
    并另起一行用「招呼语草稿：」前缀标出招呼语正文。
"""

REVIEW_PROMPT = """【任务类型：自审评估，不是生成招呼语】
下面这条**已有**招呼语已完整提供，请**直接评估**：不要反问用户、不要索取任何信息、不要要求补充、不要给示例、不要输出 Markdown 表格/列表——只输出评分 JSON。

## 待评估招呼语
{greeting}

## 岗位
{title} @ {company}

## 评估维度（每项1-10分）
1. naturalness 自然度：是否像真人发的IM消息，而非模板
2. relevance 相关性：是否针对该岗位突出匹配点
3. differentiation 差异化：是否能从众多招呼中脱颖而出

请严格按JSON格式输出，不要输出其他内容：
{{"evaluation": {{"naturalness": 8, "relevance": 7, "differentiation": 6, "average_score": 7.0, "status": "passed", "feedback": {{"strengths": [], "weaknesses": [], "improvement_suggestions": []}}}}}}
"""

MAX_GREETING_LEN = 150


def _truncate(text, limit):
    text = str(text or "")
    if len(text) <= limit:
        return text
    marker = "\n...[已裁剪]...\n"
    available = max(limit - len(marker), 2)
    head = max(int(available * 0.7), 1)
    return f"{text[:head]}{marker}{text[-(available - head):]}"


def _normalize_greeting(response):
    """剥代码围栏/JSON包裹/前缀/报告块；>150 字按标点截断；拒绝"抱歉/无法"类空答。

    增强：中台专用智能体（聊天小能手 llmai_body_<部署ID>）
    会输出「自我介绍 + 📝 招呼语草稿 + 🔍 自审报告」的 Markdown 报告格式，
    招呼语正文在「招呼语草稿/话术草稿/打招呼话术」标题后的引用块（> 开头）里。
    此处优先提取该块，避免把元信息当招呼语。
    """
    if not isinstance(response, str) or not response.strip():
        return None
    greeting = response.strip()

    # 【新增】提取「招呼语草稿」引用块（专用智能体报告格式：标题后跟 > 引用行）
    # 兼容变体：招呼语草稿 / 话术草稿 / 拟发送招呼语（草稿） / 打招呼话术 等
    m = re.search(
        r"(?is)(?:招呼语|话术|打招呼话术|问候语)\s*[（(]?\s*(?:草稿|初版|初稿)\s*[）)]?\s*[：: ]*\n+\s*>\s*(.{10,}?)(?=\n\s*(?:###|$)|\Z)",
        greeting,
    )
    if not m:
        # 兜底：任一带「草稿/话术/招呼语」关键字的标题后的首个 > 引用块
        m = re.search(
            r"(?is)^.*?(?:招呼语|话术|打招呼话术).{0,20}\n+\s*>\s*(.{10,}?)(?=\n\s*(?:###|$)|\Z)",
            greeting,
        )
    if m:
        greeting = m.group(1).strip()
        # 去掉尾部可能带上的分隔线/空行
        greeting = re.sub(r"\n\s*---+\s*$", "", greeting).strip()

    if not m:
        # 【新增·容错】行内格式兜底：招呼语草稿：xxx（同段、无 > 引用块，截取到本段结束）
        # 兼容 **招呼语草稿**： 加粗包裹（\*{0,2} 在关键词前后各一次）
        m = re.search(
            r"(?is)\*{0,2}(?:招呼语|话术|打招呼话术|问候语)\s*[（(]?\s*\*{0,2}(?:草稿|初版|初稿)\s*[）)]?\s*\*{0,2}\s*[：:]\s*([^\n]{10,})",
            greeting,
        )
        if m:
            greeting = m.group(1).strip().strip('"\'“”‘’').strip()

    m = re.fullmatch(r"```(?:json|text|markdown|md)?\s*(.*?)\s*```", greeting,
                     flags=re.IGNORECASE | re.DOTALL)
    if m:
        greeting = m.group(1).strip()
    if greeting.startswith(("{", "[")):
        try:
            parsed = json.loads(greeting)
            greeting = _json_greeting_text(parsed)
            if greeting is None:
                return None
        except (json.JSONDecodeError, TypeError):
            return None
    greeting = re.sub(r"^\s*(?:最终)?(?:打招呼语|招呼语|消息内容|回复)\s*[:：]\s*", "", greeting, count=1)
    greeting = greeting.strip().strip('"\'“”‘’').strip()
    if not greeting:
        return None
    if re.fullmatch(r"(?is)(?:抱歉|无法|不能).{0,80}", greeting):
        return None
    if len(greeting) > MAX_GREETING_LEN:
        cut = greeting[:MAX_GREETING_LEN]
        for sep in ("。", "！", "？", "～", "\n"):
            idx = cut.rfind(sep)
            if idx > 50:
                greeting = cut[:idx + 1]
                break
        else:
            greeting = cut
    # 【新增·容错】自我介绍污染拒绝：整段以"我是…小禹/AI/助手"开头 → 智能体没输出招呼语，拒绝入库
    if re.match(r"(?is)^\s*(?:你好！?)?我是.{0,24}(?:小禹|AI|智能助手|助手)", greeting):
        return None
    return greeting.strip() or None


def _json_greeting_text(value):
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        for item in value:
            nested = _json_greeting_text(item)
            if nested:
                return nested
        return None
    if isinstance(value, dict):
        for key in ("greeting", "message", "text", "content"):
            nested = _json_greeting_text(value.get(key))
            if nested:
                return nested
        for key in ("data", "result", "output"):
            nested = _json_greeting_text(value.get(key))
            if nested:
                return nested
    return None


def _parse_review(response):
    """从自审输出提取评分。支持三种格式（经实测）：
      1) 聊天小能手专用智能体 JSON：{"evaluation": {"naturalness": 8.5, "relevance": 9.0,
         "differentiation": 7.5, "average_score": 8.33, "status": "passed",
         "feedback": {"weaknesses": [...], "improvement_suggestions": [...]}}}
      2) 通用 JSON：{"naturalness": 8, "relevance": 7, "differentiation": 6, "avg": 7.0, "critique": "..."}
      3) Markdown 报告：「自然度：8.5/10 相关性：9.0/10 差异化：8.0/10 综合评分：8.5/10」
    """
    if not isinstance(response, str) or not response.strip():
        return None

    # 跑题反问检测（合法 JSON 评分不受影响；检测放在 JSON 解析之后）
    def _looks_off_topic(text):
        markers = [
            "尚未提供", "请提供以下信息", "请告诉我", "无法直接",
            "缺少目标岗位", "请补充以下", "为了帮你", "你目前尚未",
            "请先提供", "没有收到你的",
        ]
        return any(m in text for m in markers)

    # 格式 1：JSON（兼容专用智能体 evaluation 结构与通用 avg 结构）
    for idx, char in enumerate(response):
        if char != "{":
            continue
        try:
            parsed, _ = json.JSONDecoder().raw_decode(response[idx:])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(parsed, dict):
            continue
        ev = parsed.get("evaluation") if isinstance(parsed.get("evaluation"), dict) else parsed
        try:
            avg = float(ev.get("average_score", ev.get("avg", -1)))
        except (TypeError, ValueError):
            avg = -1
        if not 1 <= avg <= 10:
            continue
        natural = ev.get("naturalness")
        relevance = ev.get("relevance")
        diff = ev.get("differentiation")
        fb = ev.get("feedback") if isinstance(ev.get("feedback"), dict) else {}
        weaknesses = fb.get("weaknesses") if isinstance(fb.get("weaknesses"), list) else []
        suggestions = fb.get("improvement_suggestions") if isinstance(fb.get("improvement_suggestions"), list) else []
        critique = str(parsed.get("critique") or ev.get("critique") or "")
        if not critique and weaknesses:
            critique = "；".join(str(w) for w in weaknesses[:2])
        if not critique and suggestions:
            critique = "；".join(str(s) for s in suggestions[:2])
        return {
            "naturalness": int(round(float(natural))) if natural is not None else None,
            "relevance": int(round(float(relevance))) if relevance is not None else None,
            "differentiation": int(round(float(diff))) if diff is not None else None,
            "avg": round(avg, 1),
            "critique": critique[:200],
            "optimized_draft": fb.get("optimized_draft", "") if isinstance(fb.get("optimized_draft"), str) else "",
        }

    # 格式 2：Markdown 报告（自然度/相关性/差异化 + 综合评分）
    # 先拒绝跑题反问输出（如"尚未提供招呼语/请提供以下信息"），避免从反问文本误提取假评分
    if _looks_off_topic(response):
        return None

    def _pick_num(pattern):
        m = re.search(pattern, response)
        return float(m.group(1)) if m else None

    # 兼容：`自然度：8.5/10` / `自然度 (9/10)` / `**自然度** | **8.5** |` 表格 / `自然度: 8分`
    natural = _pick_num(r"(?is)自然度[^\d]*(\d+(?:\.\d+)?)")
    relevance = _pick_num(r"(?is)相关性[^\d]*(\d+(?:\.\d+)?)")
    diff = _pick_num(r"(?is)差异化[^\d]*(\d+(?:\.\d+)?)")
    avg = _pick_num(r"(?is)(?:综合评分|总分|平均分|均分)[^\d]*(\d+(?:\.\d+)?)")
    if avg is None and natural is not None and relevance is not None and diff is not None:
        avg = round((natural + relevance + diff) / 3.0, 1)
    if avg is None or not (1 <= avg <= 10):
        return None
    critique_m = re.search(r"(?is)(?:改进建议|优化建议|critique)\s*[:：]\s*(.{5,60})", response)
    return {
        "naturalness": int(round(natural)) if natural is not None else None,
        "relevance": int(round(relevance)) if relevance is not None else None,
        "differentiation": int(round(diff)) if diff is not None else None,
        "avg": avg,
        "critique": critique_m.group(1).strip() if critique_m else "",
    }


def _call_ai(prompt, purpose, config):
    """调中台智能体。经实测：生成(greeting)用专用智能体(招呼语质量高，
    已修 normalize 提取报告格式)；自审(greeting_review)回退通用智能体(专用智能体
    会把自审请求误当生成请求而跑题，通用智能体输出 JSON 稳定)。
    """
    ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
    if purpose == "greeting_review":
        # 修复：自审也用【聊天小能手】专用智能体（强化 REVIEW_PROMPT 措辞后
        # 不会跑题；_parse_review 已兼容其 evaluation JSON 结构）。不再回退通用智能体。
        assistant_id = ai_cfg.get("assistant_id", "") or config.get("assistant_id", "")
        name = "聊天小能手-自审"
    else:
        assistant_id = ai_cfg.get("assistant_id", "") or config.get("assistant_id", "")
        name = "聊天小能手"
    if not assistant_id:
        raise RuntimeError("未配置 ai.assistant_id（小禹AI中台智能体 ID）")
    timeout = ai_cfg.get("greeting_timeout_seconds", 180)
    return common.call_assistant(prompt, assistant_id, purpose=purpose, timeout=timeout, name=name)


def _extract_metric_numbers(text):
    """提取文本中的量化成果数字（百分比/耗时），返回归一化集合。

    例：'3.2s'/'1.1s'/'66%'/'提升40%' → {'3.2s','1.1s','66%','40%'}
    只提取「数字+单位(% / s / ms / 秒 / 毫秒)」模式，避免拦截话术常规数字（出勤天数等）。
    """
    text = str(text or "")
    nums = set()
    for pat in (r"(\d+(?:\.\d+)?)\s*(?:%|％)", r"(\d+(?:\.\d+)?)\s*(?:s|ms|秒|毫秒)"):
        for m in re.finditer(pat, text):
            nums.add(m.group(0).replace(" ", "").lower())
    return nums


_PERF_KEYWORDS = ("首屏", "加载", "耗时", "性能", "提升", "优化", "提速", "降低", "减少", "重构", "降至", "降到")


def _extract_perf_numbers(text):
    """提取性能语义上下文（首屏/加载/耗时/提升/优化等关键词 ±20 字）内的量化数字。

    解决纯数字集合校验的语义漏洞：简历可能有"冲突率下降40%"，而招呼语写"首屏加载提升40%"
    属虚构——必须按语义上下文关联校验。数字必须带单位（% / ms / s / 秒 / 毫秒），防误拆。"""
    text = str(text or "")
    nums = set()
    num_re = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|％|ms|s|秒|毫秒)")
    for kw in _PERF_KEYWORDS:
        for m in re.finditer(kw, text):
            ctx = text[max(0, m.start() - 20):m.end() + 20]
            for n in num_re.finditer(ctx):
                nums.add(n.group(0).replace(" ", "").lower())
    return nums


def _greeting_has_fake_numbers(greeting, resume_text):
    """校验招呼语中的性能成果数字（首屏/加载/耗时/提升等上下文）是否与简历一致。

    返回 True = 存在简历未提及的性能数字（虚构/改写）→ 应拒绝。
    简历本身无性能数字或招呼语无性能数字时不做拦截（不误伤话术常规数字）。"""
    resume_perf = _extract_perf_numbers(resume_text)
    if not resume_perf:
        return False
    greeting_perf = _extract_perf_numbers(greeting)
    if not greeting_perf:
        return False
    fake = greeting_perf - resume_perf
    return bool(fake)


_QUOTED_PROJECT_RE = re.compile(r"[“\"]([^”\"]{2,24})[”\"]")


def _build_perf_hint(resume_text):
    """从简历提取可用的性能数字白名单，注入生成 prompt（让模型首次就只用这些数字）。

    返回示例："只允许使用：1.1s、3.2s、66%（简历原文中的性能数字）；不得出现其他数字。"
    简历无性能数字时返回提示"不要编造任何量化数字"。"""
    perf = _extract_perf_numbers(resume_text)
    if perf:
        return f"只允许使用：{'、'.join(sorted(perf))}（简历原文中的性能数字，逐字引用）；不得出现其他量化数字，不得改写数值。"
    return "简历未提供量化成果，招呼语中不要编造任何数字（百分比/耗时/人数等）。"


def _greeting_has_fake_project(greeting, resume_text):
    """校验招呼语中带引号的项目名是否在简历中出现过（以引号标注）。

    简历未用引号标注任何项目名时，招呼语不应凭空出现带引号的项目名
    （如"校园二手交易平台"——简历原文是裸文本"校园招聘信息聚合平台"）。
    返回 True = 存在虚构引号项目名 → 应拒绝。"""
    resume_quoted = set(_QUOTED_PROJECT_RE.findall(str(resume_text or "")))
    greeting_quoted = set(_QUOTED_PROJECT_RE.findall(str(greeting or "")))
    if not greeting_quoted:
        return False
    if resume_quoted:
        # 简历有引号标注的项目名 → 招呼语引号内容必须都来自简历
        fake = greeting_quoted - resume_quoted
        return bool(fake)
    # 简历无任何引号标注 → 招呼语出现带引号的项目名即视为虚构
    return True


def generate_greeting(job, resume_summary, config, critique=""):
    """生成一条招呼语；失败返回 None。

    本地硬校验（_greeting_has_fake_numbers）拦截虚构量化数字：
    首次失败时把"简历可用的性能数字"回填为 critique 重试一次（critique 注入 prompt），
    仍失败才返回 None。"""
    jd_limit = 500
    jd_summary = _truncate(job.get("jd", ""), jd_limit) or "无详细描述"
    critique_section = f"\n11. 上次生成的问题: {critique}，请避免此问题\n" if critique else ""
    profile = config.get("profile", {}) if isinstance(config, dict) else {}
    highlights = profile.get("extra_highlights", []) or []
    portfolio = profile.get("portfolio_url", "")
    lines = [f"- {h}" for h in highlights]
    if portfolio:
        lines.append(f"- 个人作品集网址：{portfolio}")
    extra = "\n".join(lines) if lines else "（无额外亮点配置）"

    prompt = GREETING_PROMPT.format(
        resume_summary=_truncate(resume_summary, 1500),
        title=job.get("title", ""),
        company=job.get("company", ""),
        salary=job.get("salary", "") or "面议",
        jd_summary=jd_summary,
        match_reason=_truncate(job.get("score_reason", ""), 240),
        extra_highlights=_truncate(extra, 500),
        perf_hint=_build_perf_hint(resume_summary),
        critique_section=critique_section,
    )
    try:
        response = _call_ai(prompt, "greeting", config)
    except Exception:
        return None
    greeting = _normalize_greeting(response)
    if not greeting:
        return None
    # 【本地硬校验·逐字引用兜底】招呼语中性能数字（首屏/加载/耗时等上下文）必须在简历原文出现过，
    # 虚构/改写（如"40%"简历为"66%"）→ 拒绝（中台模型润色本性无法仅靠 prompt 约束）
    if _greeting_has_fake_numbers(greeting, resume_summary) or _greeting_has_fake_project(greeting, resume_summary):
        # 首次失败：把简历可用的性能数字回填为 critique，让模型重试一次
        if not critique:
            fake = _extract_perf_numbers(greeting) - _extract_perf_numbers(resume_summary)
            real = "、".join(sorted(_extract_perf_numbers(resume_summary)))
            retry = f"上次生成的量化数字（{'、'.join(sorted(fake))}）不在简历中；简历可用的性能数字只有：{real}，请严格逐字使用，不要改写或新增；也不要用引号标注简历中不存在的项目名"
            return generate_greeting(job, resume_summary, config, retry)
        return None
    return greeting


def review_greeting(greeting, job, config):
    """自审一条招呼语；返回 {naturalness,relevance,differentiation,avg,critique} 或 None。"""
    prompt = REVIEW_PROMPT.format(
        title=job.get("title", ""),
        company=job.get("company", ""),
        greeting=greeting,
    )
    try:
        response = _call_ai(prompt, "greeting_review", config)
    except Exception:
        return None
    return _parse_review(response)


def generate_greetings(config, jobs, resume_summary=""):
    """批量生成 + 自审（avg>=threshold 过；critique 回填重生成，max_iterations=2）。

    返回 (ok_list, failed_list)：ok_list 为 (job, greeting) 列表。
    """
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    threshold = ai_cfg.get("greeting_review_threshold", 7.0)
    try:
        max_iterations = max(0, int(ai_cfg.get("greeting_max_iterations", 2) or 0))
    except (TypeError, ValueError):
        max_iterations = 2

    ok_list, failed_list = [], []
    for job in jobs:
        best = None
        critique = ""
        for _ in range(max_iterations + 1):
            greeting = generate_greeting(job, resume_summary, config, critique)
            if not greeting:
                break
            best = greeting
            if max_iterations == 0:
                break
            review = review_greeting(greeting, job, config)
            if review is None:
                break  # 自审失败但保留可用招呼语
            if review.get("avg", 10) >= threshold:
                break
            critique = review.get("critique", "")
        if best:
            ok_list.append((job, best))
        else:
            failed_list.append(job)
    return ok_list, failed_list
