# tailor_resume.py：按 JD 定制简历（项目经历修改专家方法论）
# -*- coding: utf-8 -*-
"""
tailor_resume.py - 按 JD 定制简历（项目经历修改专家方法论）

背景：当 Boss直聘 HR 要简历时（聊天小能手识别「附件简历请求」卡片），
先不点同意，去查看公司 JD，根据 JD 对简历做定制化（突出关键词/重组
相关性），生成「按岗位定制版 docx」+「JD 匹配诊断报告（md）」。

设计原则（对接「项目经历修改专家」原则⑦）：
  - 重组 ≠ 虚构：只调整「描述的重点、措辞、顺序」，绝不新增未在原简历
    中出现的项目/数字/头衔/技术。
  - JD 关键词只做"对齐"，不"硬套"：每条被改写的 bullet 必须能溯源到原简历。
  - 缺数据给模板 + 显式标记「待核实」，绝不编造。
  - 默认 dry-run（仅生成 docx+md，不上传、不点同意、不投递）。

双路径诊断：
  - LLM 路径（小禹AI中台，需 token）：精确 4 维拆 JD + 4 状态打标 + bullet 改写建议
  - 启发式路径（无 token）：技术/动作/行业 关键词重叠打分 + 简单重组（保底可用）

调用方式：
  CLI: python tailor_resume.py --job-id X [--resume-md path] [--out-docx path]
                                [--out-report path] [--no-llm]
  API:  from tailor_resume import tailor, fetch_jd_from_db, render_diagnosis_markdown
"""

import argparse
import json
import os
import re
import sqlite3
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ============ 关键词词典（启发式路径用） ============
# 技术栈高频词（按出现频次手挑，覆盖常见互联网岗 JD）
TECH_KEYWORDS = {
    # 语言
    "python", "java", "javascript", "typescript", "c++", "c#", "go", "golang",
    "rust", "kotlin", "swift", "php", "ruby", "scala", "r语言", "matlab",
    # 前端
    "react", "vue", "angular", "next.js", "nuxt", "webpack", "vite", "redux",
    "html", "css", "sass", "less", "tailwind", "element-plus", "antd",
    # 后端 / 框架
    "django", "flask", "fastapi", "spring", "springboot", "springboot", "express",
    "koa", "tornado", "sanic", "celery", "scrapy",
    # 数据 / 缓存
    "mysql", "postgresql", "redis", "mongodb", "elasticsearch", "sqlite",
    "kafka", "rabbitmq", "rocketmq",
    # 大数据 / ML / DL
    "tensorflow", "pytorch", "keras", "sklearn", "pandas", "numpy",
    "matplotlib", "seaborn", "hadoop", "spark", "flink", "hive", "dask",
    "dify", "agent", "rag", "prompt", "llm", "embedding",
    # 视觉
    "opencv", "yolo", "efficientnet", "mobilenet", "resnet", "tflite",
    # DevOps / 云
    "docker", "kubernetes", "k8s", "jenkins", "git", "linux", "nginx",
    "aws", "azure", "阿里云", "腾讯云",
    # 移动
    "android", "ios", "flutter", "react-native", "swiftui", "uni-app",
    # 测试
    "selenium", "pytest", "unittest", "jmeter",
    # 其他常见
    "playwright", "cdp", "selenium", "node.js", "nodejs",
    # 低代码 / Agent 交付平台（2026-09 补充：飞书 AI 交付/FDE 类岗位）
    "飞书", "lark", "机器人", "多维表格", "低代码", "无代码", "rpa",
    "ai能力", "智能体", "提示词", "知识库",
}

# 动作词（高频 HR 用语）
ACTION_KEYWORDS = {
    "负责", "主导", "搭建", "构建", "设计", "开发", "实现", "完成", "推动",
    "优化", "重构", "提升", "改进", "落地", "上线", "部署", "发布", "维护",
    "测试", "调试", "排查", "解决", "攻坚", "迭代", "升级", "沉淀", "梳理",
    "调研", "评估", "对接", "打通", "整合", "协同", "配合", "支撑", "保障",
    "运营", "监控", "告警", "培训", "分享", "评审", "code review",
    # 交付 / 解决方案岗补充（2026-09：飞书 AI 交付/FDE 类岗位高频词）
    "拆解", "抽象", "归纳", "翻译", "洞察", "交付", "验证", "演示",
    "识别", "探索", "挖掘", "跟进", "应变", "辅导", "讲解", "实施",
}

# 行业 / 业务关键词
INDUSTRY_KEYWORDS = {
    "互联网", "电商", "金融", "教育", "医疗", "游戏", "社交", "内容", "媒体",
    "广告", "营销", "增长", "运营", "零售", "物流", "制造", "汽车", "ai",
    "人工智能", "大模型", "数据", "企业服务", "saas", "教育科技", "edtech",
    "金融科技", "fintech",
    # 交付 / 方案生态补充（2026-09）
    "数字化", "数字化转型", "客户成功", "解决方案", "开放平台", "生态", "飞书",
}


# ============ 工具函数 ============

def _resume_bag(d):
    """把简历所有文本打包成小写字符串，供一致性检测/缺口分析复用。

    覆盖：姓名/求职意向/各 section title/lines。
    """
    s = (d.get("姓名") or "") + "\n"
    s += (d.get("求职意向") or "") + "\n"
    for sec in (d.get("sections") or []):
        s += (sec.get("title") or "") + "\n"
        for ln in (sec.get("lines") or []):
            s += str(ln) + "\n"
    return s.lower()


def _skills_root():
    """本模块所在 skills/<name>/scripts/ 的上一层 = skills/<name>/"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(here)


def find_jobs_db():
    """定位岗位猎手的 jobs.db（套件 7 平级部署约定）。"""
    # 兼容两种环境变量命名：JOBHUNTER_DB（chat.py）+ JOB_HUNTER_DB（其他脚本）
    env = (
        os.environ.get("JOB_HUNTER_DB", "").strip()
        or os.environ.get("JOBHUNTER_DB", "").strip()
    )
    if env and os.path.exists(env):
        return env
    # 同级 ../岗位猎手/data/jobs.db
    candidates = [
        os.path.join(_skills_root(), os.pardir, "岗位猎手", "data", "jobs.db"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "岗位猎手", "data", "jobs.db"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def fetch_jd_from_db(job_id, db_path=None):
    """从 jobs.db 读岗位 JD。返回 (job_meta, jd_text)；找不到返回 (None, '')。"""
    if not job_id:
        return None, ""
    db_path = db_path or find_jobs_db()
    if not db_path:
        return None, ""
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id, title, company, city, salary, jd, tags FROM jobs WHERE id=? LIMIT 1",
            (job_id,),
        ).fetchone()
        conn.close()
    except Exception:
        return None, ""
    if not row:
        return None, ""
    d = dict(row)
    jd = (d.get("jd") or "").strip()
    return {
        "id": d.get("id"),
        "title": d.get("title") or "",
        "company": d.get("company") or "",
        "city": d.get("city") or "",
        "salary": d.get("salary") or "",
        "tags": d.get("tags") or "",
    }, jd


# ============ JD 关键词提取（启发式） ============

def _extract_keywords_jaccard(text, keyword_set):
    """从 text 提取在 keyword_set 中的所有关键词。

    中文/长词（≥4 字符或含中文）：子串匹配。
    短拉丁词（≤3 字符）：必须词边界（\\b），避免 "go" 误匹 "构建"、避免 "r" 误匹一切。
    """
    if not text:
        return set(), []
    t = text.lower()
    found = set()
    for kw in keyword_set:
        kwl = kw.lower()
        is_short_latin = bool(re.match(r"^[a-z0-9+#.\-]+$", kwl)) and len(kwl) <= 3
        if is_short_latin:
            if re.search(r"\b" + re.escape(kwl) + r"\b", t):
                found.add(kw)
        else:
            if re.search(re.escape(kwl), t):
                found.add(kw)
    return found, sorted(found)


def parse_jd_keywords(jd_text):
    """启发式 4 维拆 JD：技能点 / 职责 / 行业 / 经验深度。返回 dict。"""
    jd = jd_text or ""
    tech_set, tech_list = _extract_keywords_jaccard(jd, TECH_KEYWORDS)
    action_set, action_list = _extract_keywords_jaccard(jd, ACTION_KEYWORDS)
    industry_set, industry_list = _extract_keywords_jaccard(jd, INDUSTRY_KEYWORDS)
    # 经验深度：抓 "X年"、"X+ 年"、"应届/实习/校招/初级/中级/高级/资深" 等
    depth_hits = []
    # 先抓区间（如 "1-3 年"、"5~10年"）
    for m in re.findall(r"(\d+\s*[-－~到至]\s*\d+\s*年(?:以上)?(?:经验|工作)?)", jd):
        depth_hits.append(m.strip())
    # 再抓单年（如 "3年经验"、"5年以上"）
    for m in re.findall(r"(\d+\s*[\+\-]?\s*年(?:以上)?(?:经验|工作)?)", jd):
        if m.strip() not in depth_hits:
            depth_hits.append(m.strip())
    if "应届" in jd or "实习生" in jd:
        depth_hits.append("应届/实习")
    if "校招" in jd:
        depth_hits.append("校招")
    if any(k in jd for k in ("高级", "资深", "专家")):
        depth_hits.append("高级/资深")
    if any(k in jd for k in ("初级", "初级工程师")):
        depth_hits.append("初级")
    return {
        "tech": tech_list,
        "tech_count": len(tech_list),
        "responsibility": action_list,
        "responsibility_count": len(action_list),
        "industry": industry_list,
        "industry_count": len(industry_list),
        "depth": depth_hits,
        "raw_jd_chars": len(jd),
    }


# ============ 简历 bullet 匹配（启发式） ============

def _bullet_score(bullet_text, jd_kw):
    """单条 bullet 与 JD 关键词的重叠分（0-1）。"""
    if not bullet_text:
        return 0.0
    t = bullet_text.lower()
    overlap = 0
    total = max(1, len(jd_kw.get("tech", [])) + len(jd_kw.get("responsibility", []))
                + len(jd_kw.get("industry", [])))
    for k in jd_kw.get("tech", []):
        if k.lower() in t:
            overlap += 2  # 技术词权重高
    for k in jd_kw.get("responsibility", []):
        if k.lower() in t:
            overlap += 1
    for k in jd_kw.get("industry", []):
        if k.lower() in t:
            overlap += 1
    return min(1.0, overlap / total)


def _classify(score):
    if score >= 0.35:
        return "直接匹配"
    if score >= 0.15:
        return "可迁移"
    if score >= 0.05:
        return "弱相关"
    return "无关"


def match_resume_heuristic(resume_data, jd_kw):
    """启发式匹配诊断：每条 bullet 打标 + section 评分。返回 diagnosis dict。"""
    sections = (resume_data or {}).get("sections") or []
    section_diag = []
    all_bullets = []
    for sec in sections:
        lines = sec.get("lines") or []
        scored = []
        sec_max = 0.0
        for ln in lines:
            sc = _bullet_score(ln, jd_kw)
            scored.append({"text": ln, "score": round(sc, 3), "state": _classify(sc)})
            sec_max = max(sec_max, sc)
            all_bullets.append({"section": sec.get("title", ""), **scored[-1]})
        section_diag.append({
            "title": sec.get("title", ""),
            "max_score": round(sec_max, 3),
            "relevance": _classify(sec_max),
            "bullets": scored,
        })
    # 总体匹配度（取所有 bullet 的最大值，代表简历中最强匹配信号）
    # 用「最强匹配」而非「平均」：避免大量弱相关 bullet 稀释掉关键匹配信号
    # 更贴合用户直觉：「这份简历和这个 JD 匹不匹配？」→ 看你简历里最强的命中
    if all_bullets:
        overall = max(b["score"] for b in all_bullets)
    else:
        overall = 0.0
    return {
        "path": "heuristic",
        "overall_score": round(overall, 3),
        "overall_state": _classify(overall),
        "sections": section_diag,
        "all_bullets": all_bullets,
        "note": "启发式（无 LLM）：仅做技术词/动作词/行业词重叠打分；精确 JD×经历诊断请配置 token 后用 LLM 路径。",
    }


# ============ LLM 路径 ============

LLM_DIAG_PROMPT = """你是「项目经历修改专家」（简历精修师）。下面是【岗位 JD】和【候选人简历内容】。

任务：按"项目经历修改专家"方法论做 JD×经历匹配诊断，并产出定制化建议。

【JD】
{jd}

【简历内容（JSON）】
{resume_json}

输出要求（严格四段式，最后只输出一个 JSON 对象，不要任何其他文字）：

{{
  "path": "llm",
  "overall_score": 0.0~1.0,
  "overall_state": "直接匹配/可迁移/明显差距/弱相关",
  "jd_breakdown": {{
    "tech": ["JD 要求的技能点"],
    "responsibility": ["JD 要求的职责"],
    "industry": ["JD 涉及的行业"],
    "depth": ["经验深度要求，如 应届/校招/1-3年/高级"]
  }},
  "sections": [
    {{
      "title": "section 名（用简历里的原 title）",
      "relevance": "直接匹配/可迁移/明显差距/弱相关/无关",
      "bullets": [
        {{"text": "bullet 原文本（逐字引用）", "state": "直接匹配/可迁移/明显差距/无关", "score": 0~1, "action": "前置/重写/保留/裁剪/补强", "rewritten": "改写后的 bullet（基于真实经历重组，不新增事实）", "reason": "为什么这么改"}}
      ]
    }}
  ],
  "tailoring_plan": {{
    "section_order": ["按相关性从高到低排序的 section title"],
    "highlights_to_lead": ["最该前置的 2-3 条 bullet（逐字引用）"],
    "keywords_to_align": ["应自然出现在简历里的 JD 关键词"]
  }},
  "fabrication_check": "已确认：所有改写均基于简历真实经历，未新增项目/数字/头衔/技术（原则⑦）"
}}
"""


def _call_zhongtai(prompt, config, timeout=120):
    """调用小禹AI中台通用智能体（参照 chat.py 自动回复的 common_mod.call_assistant）。"""
    try:
        sys.path.insert(0, os.path.join(_skills_root(), os.pardir, "GetXiaoyuAIToken"))
        import common as common_mod  # noqa: F401
    except Exception:
        pass
    # 走 chat.py 内的 common（已经能调中台）
    try:
        sys.path.insert(0, os.path.join(_skills_root(), os.pardir, "聊天小能手", "scripts"))
        import common as chat_common  # type: ignore
    except Exception:
        return None
    ai_cfg = (config or {}).get("ai", {}) if isinstance((config or {}).get("ai"), dict) else {}
    assistant_id = ai_cfg.get("assistant_id", "") or (config or {}).get("assistant_id", "")
    if not assistant_id:
        # 默认通用写作助理（岗位猎手 scorer 用的同款）；勿换成聊天小能手专用
        assistant_id = "llmai_writer_assistant"
    try:
        return chat_common.call_assistant(
            prompt, assistant_id, purpose="tailor_resume",
            timeout=ai_cfg.get("tailor_timeout_seconds", timeout),
            name="简历写手-JD定制",
        )
    except Exception as e:
        return None


def _parse_llm_json(raw):
    """容错解析 LLM 返回：标准 JSON / 半 JSON（缺引号）/ markdown code block。"""
    if not raw:
        return None
    s = raw.strip()
    # 去掉 ```json ... ```
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL)
    if m:
        s = m.group(1).strip()
    # 直接尝试
    try:
        return json.loads(s)
    except Exception:
        pass
    # 截取第一个 { 到最后一个 }
    a, b = s.find("{"), s.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(s[a:b + 1])
        except Exception:
            pass
    return None


def match_resume_llm(resume_data, jd_text, config):
    """LLM 路径诊断。"""
    if not jd_text or not (jd_text.strip()):
        return None
    prompt = LLM_DIAG_PROMPT.format(
        jd=jd_text[:3000],  # JD 太长截断
        resume_json=json.dumps(resume_data, ensure_ascii=False, indent=2)[:4000],
    )
    raw = _call_zhongtai(prompt, config or {})
    if not raw:
        return None
    parsed = _parse_llm_json(raw)
    if not parsed or not isinstance(parsed, dict):
        return None
    parsed["path"] = "llm"
    return parsed


# ============ JD 人话化（humanize） ============

HUMANIZE_PROMPT = """你是求职顾问。请把下面的【岗位JD】翻译成「给非技术/普通人看得懂的大白话」，并提取关键信息。

要求：
- plain_summary：两三句话讲清这份工作到底是做什么的（不许照抄 JD 原句，要换成人话；如"负责 XX 系统开发"→"写代码、搭系统，让 XX 功能跑起来"）。
- daily_work：日常工作内容清单（≤6 条，人话）。
- hard_requirements：硬性要求（技能/学历/年限等 JD 明确要求的）。
- nice_to_have：加分项 / "优先"条件。
- experience_note：对经验门槛的判断（应届/实习/校招/1-3年/高级 等，JD 没写明就写"未写明"）。
- watchouts：这份 JD 里需要注意/可能是坑的地方（如要求全能、薪资未标、加班暗示、要求经验与职级不符），没有就空数组。

最后只输出一个 JSON 对象，不要任何其他文字：
{{
  "plain_summary": "...",
  "daily_work": ["..."],
  "hard_requirements": ["..."],
  "nice_to_have": ["..."],
  "experience_note": "...",
  "watchouts": ["..."]
}}

【岗位JD】
{jd}
"""


def humanize_jd(jd_text, config=None, force_heuristic=False):
    """把 JD 翻成大白话 + 提取关键信息。返回 dict 或 None。

    有 token → LLM 逐句人话化（HUMANIZE_PROMPT）；
    无 token / 失败 → 启发式降级（按 4 维词表归纳成一句人话模板），绝不假装逐句翻译。
    """
    if not jd_text or not jd_text.strip():
        return None
    if not force_heuristic and _token_available():
        prompt = HUMANIZE_PROMPT.format(jd=jd_text[:3000])
        raw = _call_zhongtai(prompt, config or {})
        parsed = _parse_llm_json(raw) if raw else None
        if parsed and isinstance(parsed, dict) and parsed.get("plain_summary"):
            parsed["path"] = "llm"
            return parsed
    # 启发式降级：把 4 维词表拼成一句能看懂的话（诚实标注非逐句翻译）
    jd_kw = parse_jd_keywords(jd_text)
    ind = "、".join(jd_kw["industry"][:4]) or "未识别"
    tec = "、".join(jd_kw["tech"][:8]) or "未列出明确技术栈"
    dep = "、".join(jd_kw["depth"][:3]) or "未写明"
    summary = (f"这是一份【{ind}】方向的岗位，工作里大概率会用到：{tec}；"
               f"经验门槛大致要求：{dep}。")
    return {
        "path": "heuristic",
        "plain_summary": summary,
        "daily_work": [],
        "hard_requirements": jd_kw["tech"][:8] + jd_kw["depth"][:3],
        "nice_to_have": [],
        "experience_note": "、".join(jd_kw["depth"][:3]) or "未写明",
        "watchouts": [],
        "note": "启发式解读：仅按关键词词表归纳，非逐句人话翻译——完整理解请以 JD 原文为准。",
    }


def _token_available():
    """粗略探测 token 是否可用（不强制校验，heuristic 兜底）。"""
    env = os.environ.get("XIAOYUAI_TOKEN", "").strip()
    if env:
        return True
    candidates = [
        os.path.join(_skills_root(), os.pardir, "GetXiaoyuAIToken", "assets", "config.json"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "GetXiaoyuAIToken", "assets", "config.json"),
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    cfg = json.load(f)
                if (cfg.get("token") or "").strip():
                    return True
            except Exception:
                pass
    return False


def match_resume_to_jd(resume_data, jd_text, config=None, force_heuristic=False):
    """智能选路径：有 token 走 LLM，否则启发式。"""
    if jd_text and not force_heuristic and _token_available():
        llm = match_resume_llm(resume_data, jd_text, config or {})
        if llm:
            return llm
    jd_kw = parse_jd_keywords(jd_text or "")
    return match_resume_heuristic(resume_data, jd_kw)


# ============ 应用定制（重组真实经历 + 改写落回） ============

def _bullet_text_score(bullet, jd_kw):
    return _bullet_score(bullet, jd_kw)


def _looks_new_tech(text, known_text):
    """检测 text 是否引入了 known_text 之外的技术词/数字（防虚构轻扫）。"""
    out = []
    for kw in TECH_KEYWORDS:
        if kw.lower() in text.lower() and kw.lower() not in known_text:
            out.append(kw)
    nums = [n for n in re.findall(r"\d+(?:\.\d+)?", text)
            if n not in ("1", "2", "3", "4", "5") and float(n) >= 2]
    known_nums = set(re.findall(r"\d+(?:\.\d+)?", known_text))
    new_nums = [n for n in nums if n not in known_nums]
    if new_nums:
        out.extend(f"数字:{n}" for n in new_nums)
    return out


def _ensure_bullet_prefix(line):
    """把改写文本还原成 bullets 风格：以 '· ' 开头（generate 脚本据此渲染圆点）。"""
    s = str(line).strip()
    if s.startswith("·") or s.startswith("-") or s.startswith("*"):
        return s
    return "· " + s


def apply_tailoring(resume_data, diagnosis, jd_kw=None, rewrite=True,
                    rewrite_min_score=0.30):
    """根据诊断结果重组简历（不虚构）：

    - section 按相关性重排（教育背景恒首位 / 项目前置 / 自我评价收尾）；
    - rewrite=True 时消费诊断里的 `rewritten`：对 score ≥ rewrite_min_score
      （默认 0.30，即"贴合度≥30%的优化对象"）且非裁剪/删除动作的 bullet 做改写落回；
    - 改写前做防虚构轻扫：rewritten 若引入原简历没有的技术词/数字 → 拒绝该条并记
      refused（保持原文），绝不把模型新编的措辞悄悄写进简历。

    返回新 resume_data dict；改写统计写进 diagnosis["rewrite"]。
    """
    import copy
    if not resume_data or not diagnosis:
        return resume_data
    jd_kw = jd_kw or parse_jd_keywords(diagnosis.get("jd_text", ""))
    original_text = _resume_bag(resume_data)
    sections = copy.deepcopy(resume_data.get("sections") or [])

    # 1) section 级相关性重排（教育首位，技能/评价定位，其余按分）
    def _sec_score(sec):
        # 2026-09 修正：原用 avg，混合行（项目名/描述/链接非 bullet）会拉低排序 → 项目被排到无关 section 之后。
        # 改用 max(最高单 bullet 分) 评估 section 相关性，更贴近"这段最相关的一条"判断；空行不计。
        lines = [ln for ln in (sec.get("lines") or []) if str(ln).strip()]
        if not lines:
            return 0.0
        return max(_bullet_text_score(ln, jd_kw) for ln in lines)

    sections_scored = [(sec, _sec_score(sec)) for sec in sections]

    def _sort_key(item):
        sec, sc = item
        t = (sec.get("title") or "").strip()
        # 个人简介恒排最顶（在信息栏之下、教育背景之前）
        if t in ("个人简介",):
            return (-1, -sc)
        if t in ("教育背景",):
            return (0, -sc)
        # 2026-09 修正：项目/工作/校园经历在 group 1 内，按分排序易被无关 section 抢位。
        # 把"项目/实习/工作/校园"组提前到 (0.5, -sc)，保证它们恒排在"技能/评价"之前。
        # 2026-09-03 进一步细分：学生工作放进 (3, -sc) 组，落在技能之后、自我评价之前，
        # 与 v3 清单补齐版（用户确认）的标准版式「项目→技能→学生工作」一致。
        if t in ("项目经历", "实习经历", "工作经历", "校园经历"):
            return (0.5, -sc)
        if t in ("技能特长", "技能证书", "掌握技能"):
            return (2, -sc)
        if t in ("学生工作",):
            return (3, -sc)
        if t in ("自我评价", "个人优势"):
            return (4, -sc)
        return (1, -sc)  # 其他未知 section 走兜底
    sections_scored.sort(key=_sort_key)
    new_sections = [s for s, _ in sections_scored]

    # 2) bullet 级改写落回（仅 LLM 路径会带 rewritten）
    applied, refused = [], []
    if rewrite:
        diag_sections = {(s.get("title") or ""): (s.get("bullets") or [])
                         for s in (diagnosis.get("sections") or [])}
        for sec in new_sections:
            title = (sec.get("title") or "").strip()
            bullets = diag_sections.get(title, [])
            lines = sec.get("lines") or []
            by_text = {}
            for b in bullets:
                if isinstance(b, dict) and b.get("text"):
                    by_text.setdefault(str(b["text"]).strip(), b)
            out_lines = []
            for i, ln in enumerate(lines):
                raw = str(ln)
                bullet = bullets[i] if i < len(bullets) and isinstance(bullets[i], dict) else None
                if bullet is None:
                    bullet = by_text.get(raw.strip())
                if not isinstance(bullet, dict):
                    out_lines.append(raw)
                    continue
                rewritten = (bullet.get("rewritten") or "").strip()
                action = bullet.get("action") or ""
                try:
                    score = float(bullet.get("score") or 0.0)
                except (TypeError, ValueError):
                    score = 0.0
                state = bullet.get("state") or ""
                drop_action = any(k in action for k in ("裁剪", "删除", "删"))
                if (rewritten and rewritten != raw.strip()
                        and not drop_action
                        and state in ("直接匹配", "可迁移", "弱相关")
                        and score >= rewrite_min_score):
                    new_tech = _looks_new_tech(rewritten, original_text)
                    if new_tech:
                        refused.append({"text": raw.strip()[:60],
                                        "reason": f"改写引入新词: {new_tech[:5]}"})
                        out_lines.append(raw)
                    else:
                        is_bullet_style = raw.strip().startswith(("·", "-", "*"))
                        out_lines.append(_ensure_bullet_prefix(rewritten)
                                         if is_bullet_style else rewritten)
                        applied.append({"from": raw.strip()[:40],
                                        "to": rewritten[:60]})
                        continue
                out_lines.append(raw)
            sec["lines"] = out_lines

    out = dict(resume_data)
    out["sections"] = new_sections
    diagnosis["rewrite"] = {
        "applied": applied,
        "applied_count": len(applied),
        "refused": refused,
        "refused_count": len(refused),
        "rewrite_min_score": rewrite_min_score,
    }
    return out


# ============ 缺口补充建议（suggest_gaps + 人工确认并入） ============

_EMPTY = "（待如实补充后填写）"


def _project_hint(kw):
    """给缺口技术词配一个「应届生 1-2 周可完成」的项目 hint（避免空泛）。"""
    table = {
        "pytorch": "用 CNN 做图像分类 / 迁移学习",
        "tensorflow": "手写数字识别 / 文本情感分类",
        "django": "带登录鉴权的博客/管理后台",
        "flask": "REST API + SQLite 的待办/笔记服务",
        "fastapi": "带 Swagger 文档的图书/订单 CRUD API",
        "redis": "给服务加缓存层 + 排行榜",
        "mysql": "电商订单表设计与慢查询优化",
        "kafka": "日志/消息的生产消费 Demo",
        "docker": "把服务容器化 + docker-compose 编排",
        "linux": "写一个自动化部署/巡检 Shell 脚本",
        "rag": "本地文档问答机器人（embedding + 向量检索）",
        "agent": "用 LLM API 搭一个能调工具的多步 Agent",
        "dify": "在 Dify 上编排一个带知识库的问答工作流",
        "llm": "调用大模型 API 做摘要/客服 Demo",
        "selenium": "写一个自动化的数据采集/报表脚本",
        "playwright": "端到端自动化测试脚本",
        "opencv": "人脸检测 / 文档扫描矫正",
        "react": "待办/看板类前端页面 + 接口对接",
        "vue": "后台管理页 + 表格/表单",
        "prompt": "做一个提示词工程对比实验并沉淀模板",
    }
    return table.get(kw.lower(), "一个能体现该技能的练手 Demo")


def _suggest_item(idx, kw_type, keyword, why, suggestion, bullet_template, target_section):
    return {
        "id": idx,
        "type": kw_type,
        "keyword": keyword,
        "why": why,
        "suggestion": suggestion,
        "bullet_template": bullet_template,
        "target_section": target_section,
        "status": "建议",
    }


def suggest_gaps(resume_data, jd_kw, resume_text=None):
    """按 JD 与简历差异生成「缺口 + 补写建议」（确定性词差集，无需 token）。

    每条缺口含：为什么缺 / 建议补什么（可执行小项目）/ 可粘贴的 bullet 模板 /
    建议放入的 section。返回 list[dict]，id 从 1 递增，供 CLI/上层两步确认用。
    """
    jd_kw = jd_kw or {}
    resume_text = resume_text or _resume_bag(resume_data or {})
    items = []

    # ① 技术栈缺口（JD 要求但简历全篇未出现）
    for kw in jd_kw.get("tech", []):
        if kw.lower() in resume_text:
            continue
        why = f"JD 明确要求「{kw}」，当前简历全文未出现该技能，命中 ATS/HR 关键词会吃亏。"
        suggestion = (f"补法：做一个用到 {kw} 的小练习/课程项目（1-2 周量级），"
                      f"把产出写成一行经历；不要只把 {kw} 塞进技能清单而无项目佐证。")
        items.append(_suggest_item(
            len(items) + 1, "tech", kw, why, suggestion,
            f"使用 {kw} 完成一个小项目（如：{_project_hint(kw)}），{_EMPTY}",
            "项目经历"))
    # ② 经验深度缺口（JD 写年限/高级而简历无工作/实习经历佐证）
    depth = jd_kw.get("depth") or []
    has_work = any(
        ("工作" in (s.get("title") or "") or "实习" in (s.get("title") or ""))
        for s in (resume_data.get("sections") or []) if isinstance(s, dict))
    senior_flag = any(any(k in d for k in ("高级", "资深", "专家", "年")) for d in depth)
    if senior_flag and not has_work:
        items.append(_suggest_item(
            len(items) + 1, "depth", "、".join(depth[:3]),
            f"JD 经验门槛写的是「{'、'.join(depth[:3])}」，简历尚无全职/实习经历直接佐证。",
            "补法：应届/实习定位下用「实习 + 高相关项目」组合证明能力上限；若岗位硬性要求全职年限，如实告知无法靠简历补全，建议换目标。",
            "（如实补充一段与岗位强相关的实习/项目经历，含量化结果）",
            "工作经历"))
    # ③ 行业/业务词缺口（JD 行业词全未命中，投递方向漂移风险）
    ind_gap = [x for x in jd_kw.get("industry", []) if x.lower() not in resume_text]
    if ind_gap:
        items.append(_suggest_item(
            len(items) + 1, "industry", "、".join(ind_gap[:4]),
            f"JD 属于「{'、'.join(ind_gap[:4])}」方向，简历中未见对应行业/业务关键词。",
            "补法：把已有经历里与该行业相关的部分用 JD 语言显式点出（真实相关才写），或补一个该行业场景的小项目。",
            "（将现有经历中与__行业/业务相关的动作显式点出，或补充__场景小项目）",
            "项目经历"))
    return items


def apply_suggestions(resume_data, confirmed_items, resume_text=None):
    """把用户已确认的缺口建议并入简历（并入 bullet_template，记为人工确认新增）。

    模板内含「待如实补充后填写」占位——用户须在投递前把占位替换成真实内容；
    新增项随后在 validate_no_fabrication 中凭 confirmed_texts 放行。
    返回 (new_data, added_list)。
    """
    import copy
    data = copy.deepcopy(resume_data)
    added = []
    for it in confirmed_items:
        if not isinstance(it, dict) or not it.get("bullet_template"):
            continue
        target = (it.get("target_section") or "项目经历").strip()
        tpl = str(it["bullet_template"]).strip()
        sec = next((s for s in data.get("sections", [])
                    if (s.get("title") or "").strip() == target), None)
        if sec is None:
            sec = {"title": target, "lines": []}
            data.setdefault("sections", []).append(sec)
        lines = sec.setdefault("lines", [])
        is_skill_sec = "技能" in target
        lines.append(tpl if is_skill_sec else _ensure_bullet_prefix(tpl))
        added.append({"id": it.get("id"), "keyword": it.get("keyword"),
                      "bullet": tpl, "section": target})
    return data, added


# ============ 硬校验：绝不虚构 ============

def validate_no_fabrication(original_data, new_data, confirmed_texts=None):
    """硬规则：定制版不得新增任何原简历未出现的项目名/数字/头衔/技术词。

    confirmed_texts：用户**已人工确认**将补写（或已如实完成）的内容清单——
    这些文本里的新词/新数字被放行，同时计入返回的 confirmed_note，供报告追溯。
    返回 (passed: bool, issues: list[str])。保守策略：有任何可疑就报错。
    """
    issues = []
    orig_text = _resume_bag(original_data)
    confirmed_texts = confirmed_texts or []
    # 人工确认的新增内容视同"已知事实"拼进检测基（放行其新词/新数字）
    base_text = orig_text + "\n" + "\n".join(confirmed_texts).lower()
    new_text = _resume_bag(new_data)
    # 数字一致性：原简历中所有数字必须出现在新简历
    orig_nums = set(re.findall(r"\d+(?:\.\d+)?", base_text))
    new_nums = set(re.findall(r"\d+(?:\.\d+)?", new_text))
    only_new = sorted(new_nums - orig_nums)
    # 过滤常见非敏感数字（页码/单字符）
    only_new = [n for n in only_new if n not in ("1", "2", "3", "4", "5") and float(n) >= 2]
    if only_new:
        issues.append(f"新增未在原简历出现的数字: {only_new}（可能被改写注入，需人工核实）")
    # 项目/公司名一致性：检测新出现的技术词（相对原简历 + 人工确认清单）
    suspect_tech = set()
    for kw in TECH_KEYWORDS:
        if kw.lower() in new_text and kw.lower() not in base_text:
            suspect_tech.add(kw)
    if suspect_tech:
        issues.append(f"新增未在原简历出现的技术词: {sorted(suspect_tech)}（建议人工复核）")
    return (len(issues) == 0), issues


# ============ 诊断报告（Markdown） ============

def render_diagnosis_markdown(diagnosis, job_meta=None, jd_text=None):
    """生成可读 JD×经历匹配诊断报告（Markdown）。返回字符串。"""
    job_meta = job_meta or {}
    out = []
    out.append(f"# JD 匹配诊断报告")
    out.append("")
    if job_meta:
        out.append(f"**岗位**: {job_meta.get('title','')} @ {job_meta.get('company','')}  ")
        out.append(f"**城市**: {job_meta.get('city','')}  ")
        if job_meta.get('salary'):
            out.append(f"**薪资**: {job_meta.get('salary','')}  ")
    out.append(f"**诊断路径**: {diagnosis.get('path','?')}  ")
    out.append(f"**总体匹配度**: {diagnosis.get('overall_score',0):.2f} ({diagnosis.get('overall_state','-')})")
    out.append("")

    # JD 人话版（看得懂版）
    if diagnosis.get("humanized"):
        hz = diagnosis["humanized"]
        out.append("## JD 人话版（大白话解读）")
        out.append("")
        out.append(f"- **一句话**：{hz.get('plain_summary','')}")
        if hz.get("daily_work"):
            out.append(f"- **日常做什么**：{' / '.join(hz['daily_work'][:6])}")
        if hz.get("hard_requirements"):
            out.append(f"- **硬性要求**：{' / '.join(hz['hard_requirements'][:8])}")
        if hz.get("nice_to_have"):
            out.append(f"- **加分项**：{' / '.join(hz['nice_to_have'][:6])}")
        if hz.get("experience_note"):
            out.append(f"- **经验门槛**：{hz['experience_note']}")
        if hz.get("watchouts"):
            out.append(f"- **注意/可能是坑**：{' / '.join(hz['watchouts'][:5])}")
        if hz.get("path") == "heuristic" or hz.get("note"):
            out.append("")
            out.append(f"> {hz.get('note','启发式解读，完整理解请以 JD 原文为准。')}")
        out.append("")

    if jd_text:
        out.append("## JD 原文（摘要）")
        out.append("")
        out.append(jd_text.strip()[:1200] + ("…" if len(jd_text.strip()) > 1200 else ""))
        out.append("")

    if "jd_breakdown" in diagnosis:
        bd = diagnosis["jd_breakdown"]
        out.append("## JD 四维拆解")
        for k, label in [("tech", "技能点"), ("responsibility", "职责"), ("industry", "行业"), ("depth", "经验深度")]:
            v = bd.get(k) or []
            if v:
                out.append(f"- **{label}**: {' / '.join(v)}")
        out.append("")

    out.append("## 经历匹配诊断（逐条）")
    out.append("")
    for sec in (diagnosis.get("sections") or []):
        out.append(f"### {sec.get('title','-')}（相关性: {sec.get('relevance','-')}）")
        for b in (sec.get("bullets") or []):
            if not isinstance(b, dict):
                out.append(f"- {str(b)[:80]}")
                continue
            txt = b.get("text", "")
            state = b.get("state", "")
            score = b.get("score", "")
            action = b.get("action", "")
            rewritten = b.get("rewritten", "")
            reason = b.get("reason", "")
            line = f"- **{state}** (`{score}`) {txt[:80]}"
            if action:
                line += f" → **{action}**"
            if rewritten and rewritten != txt:
                line += f"\n  - 改写: {rewritten[:100]}"
            if reason:
                line += f"\n  - 理由: {reason[:80]}"
            out.append(line)
        out.append("")

    if diagnosis.get("tailoring_plan"):
        tp = diagnosis["tailoring_plan"]
        out.append("## 定制方案")
        if tp.get("section_order"):
            out.append(f"- **章节顺序（按相关性）**: {' → '.join(tp['section_order'])}")
        if tp.get("highlights_to_lead"):
            out.append("- **最该前置的 bullets**:")
            for h in tp["highlights_to_lead"][:5]:
                out.append(f"  - {h[:80]}")
        if tp.get("keywords_to_align"):
            out.append(f"- **JD 关键词对齐**: {' / '.join(tp['keywords_to_align'][:12])}")
        out.append("")

    # 改写落回统计（rewrite=True 时）
    rw = diagnosis.get("rewrite") or {}
    if rw.get("applied_count") or rw.get("refused_count"):
        out.append("## 贴合内容自动改写（≥30% 贴合 bullet 优化落回）")
        out.append("")
        out.append(f"- **已改写落回 docx**: {rw.get('applied_count', 0)} 条")
        for a in rw.get("applied", [])[:10]:
            out.append(f"  - 「{a.get('from','')}」 → 「{a.get('to','')}」")
        if rw.get("refused_count"):
            out.append(f"- **拦截未改写（防虚构）**: {rw.get('refused_count')} 条")
            for r in rw.get("refused", [])[:5]:
                out.append(f"  - 「{r.get('text','')}」 原因: {r.get('reason','')}")
        out.append("")

    # 缺口补充建议（人工两步确认：先看建议 → 确认并入）
    gs = diagnosis.get("gap_suggestions") or []
    confirmed = diagnosis.get("confirmed_additions") or []
    confirmed_ids = {c.get("id") for c in confirmed if c.get("id") is not None}
    if gs or confirmed:
        out.append("## 缺口补充建议（按 JD 建议你补什么）")
        out.append("")
        if confirmed:
            out.append(f"**已人工确认并入 {len(confirmed)} 条**（投递前请把『待如实补充』占位换成真实内容）:")
            for c in confirmed:
                out.append(f"  - ✅ [{c.get('keyword','')}] {c.get('bullet','')[:100]}")
            out.append("")
        for g in gs:
            mark = "✅ 已并入" if g.get("id") in confirmed_ids else "待确认"
            out.append(f"- **[{g.get('id')}] {g.get('keyword','')}**（{g.get('type','')}·{mark}）")
            out.append(f"  - 为什么缺：{g.get('why','')}")
            out.append(f"  - 建议补法：{g.get('suggestion','')}")
            if g.get("bullet_template"):
                out.append(f"  - 参考写法：`{g.get('bullet_template')}`（确认并入后出现在 docx）")
        out.append("")
        out.append("> 确认方式：本地跑 `tailor_resume.py ... -i` 交互式选择，或 `--add-confirmed 1,3` 批量并入。")
        out.append("")

    if diagnosis.get("note"):
        out.append(f"> {diagnosis['note']}")
        out.append("")
    out.append(f"_生成时间: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}_")
    return "\n".join(out)


# ============ 对外入口：tailor() ============

def tailor(resume_data, jd_text, job_meta=None, config=None, force_heuristic=False,
           out_docx=None, gen_docx_script=None, humanize=True, rewrite=True,
           rewrite_min_score=0.30, apply_ids=None):
    """一站式按 JD 定制简历。返回 (new_data, diagnosis, report_md, validation)。

    - humanize：把 JD 翻成人话（LLM/启发式降级），结果挂 diagnosis["humanized"]；
    - rewrite：把 ≥rewrite_min_score 贴合的 LLM 改写落回 docx（防虚构拦截）；
    - apply_ids：用户已确认并入的缺口建议 id（来自 suggest_gaps），并入结果挂
      diagnosis["confirmed_additions"]，并在防虚构校验中放行。
    """
    jd_kw = parse_jd_keywords(jd_text or "")
    diagnosis = match_resume_to_jd(resume_data, jd_text, config=config, force_heuristic=force_heuristic)
    diagnosis["jd_text"] = jd_text or ""
    if humanize:
        hz = humanize_jd(jd_text, config, force_heuristic=force_heuristic)
        if hz:
            diagnosis["humanized"] = hz

    new_data = apply_tailoring(resume_data, diagnosis, jd_kw=jd_kw,
                               rewrite=rewrite, rewrite_min_score=rewrite_min_score)
    # 把 JD 关键词回填到简历写手期望的 求职意向（如缺）
    if jd_text and not new_data.get("求职意向"):
        # 从 JD 标题里抓一个职能词
        m = re.search(r"(后端开发|前端开发|全栈开发|AI开发|算法|数据分析|产品经理|运营|测试|运维)", jd_text)
        if m:
            new_data["求职意向"] = m.group(1)

    # 缺口建议（确定性词差集）
    suggestions = suggest_gaps(resume_data, jd_kw)
    diagnosis["gap_suggestions"] = suggestions
    diagnosis["confirmed_additions"] = []

    # 用户已确认并入的项
    confirmed_items = []
    if apply_ids:
        want = {int(x) for x in apply_ids if str(x).strip().lstrip("-").isdigit()}
        confirmed_items = [s for s in suggestions if s.get("id") in want]
        if confirmed_items:
            new_data, added = apply_suggestions(new_data, confirmed_items)
            diagnosis["confirmed_additions"] = added

    confirmed_texts = [str(it.get("bullet_template") or "") for it in confirmed_items]
    passed, issues = validate_no_fabrication(resume_data, new_data,
                                             confirmed_texts=confirmed_texts)
    report_md = render_diagnosis_markdown(diagnosis, job_meta=job_meta, jd_text=jd_text)
    # 生成 docx（如提供路径）
    if out_docx and gen_docx_script and os.path.exists(gen_docx_script):
        import subprocess, tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(new_data, tf, ensure_ascii=False)
            tmp_json = tf.name
        try:
            subprocess.run(
                [sys.executable, gen_docx_script, "--data", f"@{tmp_json}",
                 "--output", out_docx, "--json"],
                check=True, capture_output=True, text=True, timeout=60, encoding="utf-8",
            )
        finally:
            try:
                os.unlink(tmp_json)
            except OSError:
                pass
    return new_data, diagnosis, report_md, (passed, issues)


# ============ CLI ============

def _load_resume_md(path):
    """简易 markdown 简历 → JSON data（与 chat.py _parse_md_resume_to_data 同构）。"""
    text = open(path, encoding="utf-8").read()
    lines = text.splitlines()
    name = (lines[0][2:].strip() if lines and lines[0].startswith("# ") else "")
    intent = phone = email = location = ""
    if len(lines) >= 2 and not lines[1].startswith("## "):
        for part in re.split(r"\s*[|｜]\s*", lines[1]):
            mm = re.match(r"(求职意向|电话|邮箱|所在地|学校)\s*[:：]\s*(.+)", part.strip())
            if not mm:
                continue
            k, v = mm.group(1), mm.group(2).strip()
            if k == "求职意向":
                intent = v
            elif k == "电话":
                phone = v
            elif k == "邮箱":
                email = v
            elif k in ("所在地", "学校") and not location:
                location = v
    sections = []
    cur_title = None
    cur_lines = []
    for ln in lines:
        if ln.startswith("## "):
            if cur_title is not None:
                sections.append({"title": cur_title, "lines": cur_lines})
            cur_title = ln[3:].strip()
            cur_lines = []
        elif cur_title is not None:
            cur_lines.append(ln)
    if cur_title is not None:
        sections.append({"title": cur_title, "lines": cur_lines})
    sections = [s for s in sections if s["title"]]
    return {
        "姓名": name, "电话": phone, "邮箱": email, "所在地": location, "求职意向": intent,
        "sections": sections or [{"title": "简历", "lines": [ln for ln in lines[1:] if ln.strip()]}],
    }


def main():
    ap = argparse.ArgumentParser(description="按 JD 定制简历（项目经历修改专家方法论）")
    ap.add_argument("--job-id", default="", help="jobs.db 里的岗位 ID")
    ap.add_argument("--resume-md", default="", help="简历 markdown 路径（默认读岗位猎手/assets/resume.live.md）")
    ap.add_argument("--jd-file", default="", help="JD 文本文件路径（覆盖 --job-id 抓的 JD）")
    ap.add_argument("--jd-text", default="", help="JD 文本（直接给字符串）")
    ap.add_argument("--out-docx", default="", help="输出定制 docx 路径")
    ap.add_argument("--out-report", default="", help="输出诊断报告 md 路径")
    ap.add_argument("--no-llm", action="store_true", help="强制走启发式（不调中台）")
    ap.add_argument("--no-humanize", action="store_true", help="跳过 JD 人话化解读（默认自动：LLM→启发式降级）")
    ap.add_argument("--rewrite-min-score", type=float, default=0.30,
                    help="贴合度≥该分数的 bullet 才做改写落回（默认 0.30，即≥30% 贴合）")
    ap.add_argument("-i", "--interactive", action="store_true",
                    help="交互式两步确认：展示诊断+缺口建议→输入编号并入→再生成 docx")
    ap.add_argument("--add-confirmed", default="",
                    help="批量并入已确认的缺口建议 id（逗号分隔，如 1,3；对应诊断报告缺口编号）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 结果")
    args = ap.parse_args()

    # 1) JD
    job_meta = None
    jd_text = ""
    if args.jd_file and os.path.exists(args.jd_file):
        jd_text = open(args.jd_file, encoding="utf-8").read()
    elif args.jd_text:
        jd_text = args.jd_text
    elif args.job_id:
        job_meta, jd_text = fetch_jd_from_db(args.job_id)

    if not jd_text and not args.no_llm:
        print(json.dumps({
            "error": "未找到 JD（job-id 不存在 / 未 enrich / 未提供 --jd-file/--jd-text）；将生成基础版本",
            "hint": "scrape 时加 --enrich-detail 补 JD；或手传 --jd-file",
        }, ensure_ascii=False))
        # 仍可继续生成基础版
    # 2) 简历
    if not args.resume_md:
        cand = os.path.join(_skills_root(), os.pardir, "岗位猎手", "assets", "resume.live.md")
        if os.path.exists(cand):
            args.resume_md = cand
    if not args.resume_md or not os.path.exists(args.resume_md):
        print(json.dumps({"error": f"未找到简历 markdown: {args.resume_md or '(空)'}"}, ensure_ascii=False))
        sys.exit(1)
    resume_data = _load_resume_md(args.resume_md)

    # 3) 找生成脚本
    gen_script = os.path.join(_skills_root(), "scripts", "generate_resume_docx.py")
    if not os.path.exists(gen_script):
        gen_script = None

    # 4) 交互式两步确认（-i）：先启发式快速预览（建议清单来自确定性词差集，
    #    与 LLM 路径无关 → 展示稳定），用户输入编号确认后再正式 tailor 生成。
    apply_ids = None
    if args.interactive:
        if not jd_text:
            print("⚠️  无 JD，交互确认无意义，走普通定制。", file=sys.stderr)
        else:
            jd_kw = parse_jd_keywords(jd_text)
            preview_diag = match_resume_heuristic(resume_data, jd_kw)
            suggestions = suggest_gaps(resume_data, jd_kw)
            hz = humanize_jd(jd_text, force_heuristic=True) if not args.no_humanize else None
            print("\n========== JD 人话版 ==========")
            if hz and hz.get("plain_summary"):
                print(f"  {hz['plain_summary']}")
            print("========== 匹配诊断（预览） ==========")
            print(f"  总体匹配度: {preview_diag.get('overall_score')} ({preview_diag.get('overall_state')})")
            print("========== 缺口补充建议 ==========")
            if not suggestions:
                print("  （无明确缺口：JD 要求技能简历均已覆盖）")
            for g in suggestions:
                print(f"  [{g['id']}] ({g['type']}) {g['keyword']}")
                print(f"      为什么缺: {g['why']}")
                print(f"      建议补法: {g['suggestion']}")
            if suggestions:
                raw = input("\n将哪些建议并入简历？(编号逗号如 1,3 / a=全部 / n=不并入) [n]: ").strip()
            else:
                raw = ""
            if raw and raw.lower() != "n":
                if raw.lower() == "a":
                    apply_ids = [g["id"] for g in suggestions]
                else:
                    apply_ids = [int(x) for x in re.split(r"[,\s，]+", raw) if x.strip().lstrip("-").isdigit()]
            print("")
    elif args.add_confirmed.strip():
        apply_ids = [int(x) for x in re.split(r"[,\s，]+", args.add_confirmed)
                     if x.strip().lstrip("-").isdigit()]

    # 5) 跑 tailor
    out_docx = args.out_docx
    new_data, diag, report_md, (passed, issues) = tailor(
        resume_data, jd_text, job_meta=job_meta, force_heuristic=args.no_llm,
        out_docx=out_docx or None, gen_docx_script=gen_script,
        humanize=not args.no_humanize, rewrite=True,
        rewrite_min_score=args.rewrite_min_score, apply_ids=apply_ids,
    )
    if args.out_report:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_report)), exist_ok=True)
        with open(args.out_report, "w", encoding="utf-8") as f:
            f.write(report_md)

    if args.json:
        print(json.dumps({
            "ok": True,
            "intent": "tailor_resume",
            "path": diag.get("path"),
            "overall_score": diag.get("overall_score"),
            "overall_state": diag.get("overall_state"),
            "job": job_meta,
            "output_docx": out_docx or None,
            "output_report": args.out_report or None,
            "validation": {"passed": passed, "issues": issues},
            "humanized_jd": diag.get("humanized"),
            "rewrite": diag.get("rewrite"),
            "gap_suggestions": diag.get("gap_suggestions") or [],
            "confirmed_additions": diag.get("confirmed_additions") or [],
            "diagnosis_summary": {
                "sections": [
                    {"title": s.get("title"), "relevance": s.get("relevance"),
                     "bullet_count": len(s.get("bullets") or [])}
                    for s in (diag.get("sections") or [])
                ],
            },
        }, ensure_ascii=False, indent=2))
    else:
        print(f"✅ JD 定制完成（{diag.get('path')}）")
        print(f"   总体匹配度: {diag.get('overall_score')} ({diag.get('overall_state')})")
        rw = diag.get("rewrite") or {}
        if rw.get("applied_count"):
            print(f"   贴合内容改写落回: {rw.get('applied_count')} 条")
        if rw.get("refused_count"):
            print(f"   ⚠️ 防虚构拦截改写: {rw.get('refused_count')} 条（详见报告）")
        confirmed = diag.get("confirmed_additions") or []
        if confirmed:
            print(f"   已并入人工确认建议: {len(confirmed)} 条（投递前把『待如实补充』占位换成真实内容）")
        print(f"   校验: {'PASS' if passed else 'WARN'} | {'; '.join(issues) if issues else '无虚构嫌疑'}")
        if diag.get("humanized"):
            print(f"   JD 人话版: {(diag['humanized'].get('plain_summary') or '')[:90]}")
        if out_docx:
            print(f"   docx: {out_docx}")
        if args.out_report:
            print(f"   报告: {args.out_report}")
        print(f"   下一步: 人工上传 docx 到 Boss直聘「附件简历」槽位 / 或在聊天窗口点【同意】按钮")


if __name__ == "__main__":
    main()