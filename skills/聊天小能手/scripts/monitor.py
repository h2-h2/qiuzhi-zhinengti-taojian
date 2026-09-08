# monitor.py：回复监测（借鉴 行业方案 executor/monitor.py，适配 zhipin 新版聊天页）
# -*- coding: utf-8 -*-
"""
monitor.py - 回复监测（借鉴 行业方案 executor/monitor.py，适配 zhipin 新版聊天页）

能力：
  1. 扫描聊天列表，识别 HR 新回复（最后一条消息非我方发送）
  2. 意图判断：要简历 / 约面试 / 普通问题 / 拒绝（关键词规则，参照 关键词规则）
  3. AI 自动回复草稿：对普通回复生成 30-100 字自然回复（走小禹AI中台，复用 ai.py）
  4. 跟进提醒：投了 N 天没回的自动提示发跟进消息（参照 跟进思路）

调用方：chat.py cmd_monitor（单次扫描，外部循环调用）。
"""

import json
import os
import re
import time

# zhipin 新版聊天列表：li[role=listitem] > .friend-content；我方消息有状态标记(已读/送达)
ITEM_SEL = "li[role=listitem]"
LAST_MSG_SEL = ".last-msg-text"
NAME_SEL = ".name-text"
STATUS_SEL = ".message-status"

# 意图关键词（参照 监测方案）
RESUME_KEYWORDS = ["发一份简历", "简历发", "发个简历", "发下简历", "发一下简历", "看看简历",
                   "看下简历", "简历给我", "发我简历", "发份简历", "方便发简历", "简历发我",
                   "附件简历", "发下附件", "发你简历", "把简历发", "简历方便发"]
# 组合规则：如「发一份你的简历过来」→ 发一份 + 简历
RESUME_PATTERNS = [
    re.compile(r"发[一123456789].{0,6}简历"),
    re.compile(r"发[一123456789]份.{0,6}简历"),
    re.compile(r"把.{0,6}简历.{0,4}(发|给)"),
]
# 简历请求卡片（参考 BossHunter _looks_like_resume_request_card）：
# Boss直聘 平台要简历是系统卡片（含「附件简历」+「是否同意/同意」+ 拒绝/同意按钮），
# 不是 HR 发的 IM 文本，识别后**不点同意按钮**（避免覆盖账号附件简历的定制优化）。
RESUME_CARD_ATTACHMENT = ["附件简历", "您的附件简历", "我的附件简历"]
RESUME_CARD_INTENT = ["是否同意", "同意", "想要一份", "请求", "获取", "发送", "发给"]
REJECTION_KEYWORDS = ["不合适", "不匹配", "不太合适", "暂时没有", "不符合", "不太符合",
                      "很遗憾", "无法推进", "不考虑", "已招满", "岗位已关闭", "对不起"]
INTERVIEW_KEYWORDS = ["面试", "约面", "什么时候方便", "安排面试", "过来聊聊", "面谈",
                      "视频面", "面试时间", "有空吗", "方便聊聊", "约个时间"]
FOLLOW_UP_DAYS = 3  # 投递 N 天没回复 → 建议跟进


def _looks_like_resume_request_card(text):
    """识别 Boss直聘 平台的"附件简历请求"系统卡片（非 HR 文本消息）。
    判定：附件简历关键词 + 请求意图关键词 + 不在 rejection 上下文中。"""
    text = text or ""
    if any(kw in text for kw in REJECTION_KEYWORDS):
        return False
    has_attach = any(kw in text for kw in RESUME_CARD_ATTACHMENT)
    has_intent = any(kw in text for kw in RESUME_CARD_INTENT)
    return has_attach and has_intent


def _extract_chat_list(page, selectors=None):
    """从聊天列表页提取会话项（含 HR 名/公司/最后消息/是否我方）。返回 list[dict]。"""
    sel = (selectors or {}).get("conversation_item", ITEM_SEL)
    last_sel = (selectors or {}).get("last_msg_text", LAST_MSG_SEL)
    my_marker = (selectors or {}).get("my_status_marker", "")
    try:
        return page.evaluate("""(args) => {
            const sel = args[0], lastSel = args[1], myMarker = args[2];
            const nodes = document.querySelectorAll(sel);
            const out = [];
            for (const n of nodes) {
                const item = n.querySelector('.friend-content') || n;
                const nameEl = item.querySelector('.name-text');
                const nameBox = item.querySelector('.name-box');
                if (!nameEl) continue;
                const spans = nameBox ? nameBox.querySelectorAll('span') : [];
                const company = spans.length >= 2 ? (spans[1].textContent || '').trim() : '';
                const hrTitle = spans.length >= 3 ? (spans[spans.length - 1].textContent || '').trim() : '';
                const lastEl = item.querySelector(lastSel || '.last-msg-text');
                const lastMsg = lastEl ? (lastEl.textContent || '').trim() : '';
                const statusEl = item.querySelector('[class*=status],[class*=read]');
                const statusText = statusEl ? (statusEl.textContent || '').trim() : '';
                const isOur = (myMarker && (item.className || '').indexOf(myMarker) >= 0)
                    || (statusText.indexOf('已读') >= 0 || statusText.indexOf('发送') >= 0 || statusText.indexOf('送达') >= 0);
                out.push({
                    hr_name: (nameEl.textContent || '').trim(),
                    company: company,
                    hr_title: hrTitle,
                    last_msg_text: lastMsg.slice(0, 200),
                    is_our_message: !!isOur,
                    has_reply: !!lastMsg && !isOur
                });
            }
            return out;
        }""", [sel, last_sel, my_marker])
    except Exception as e:
        print(json.dumps({"error": f"聊天列表解析失败: {e}"}, ensure_ascii=False))
        return []


def classify_intent(text):
    """判断 HR 消息意图：resume_request_card / resume / interview / rejection / normal。参照 关键词规则。

    顺序：先识别 Boss直聘 平台的"附件简历请求"系统卡片（不属于普通 IM 文本）；
    再回退到普通关键词分类（文本要简历/约面试/拒绝/普通）。"""
    text = text or ""
    # 1) 简历请求卡片优先（含「附件简历」+「同意/请求」且非 rejection）
    if _looks_like_resume_request_card(text):
        return "resume_request_card"
    # 2) 拒绝优先（含拒绝词的"要简历"不算要简历）
    has_rejection = any(kw in text for kw in REJECTION_KEYWORDS)
    if has_rejection:
        return "rejection"
    if any(kw in text for kw in RESUME_KEYWORDS):
        return "resume"
    if any(p.search(text) for p in RESUME_PATTERNS):
        return "resume"
    if any(kw in text for kw in INTERVIEW_KEYWORDS):
        return "interview"
    return "normal"


def _extract_name(resume_summary):
    """从简历文本提取姓名（首行 '# 姓名' 或第一段首词），无则返回空（不写死人名）"""
    if not resume_summary:
        return ""
    text = resume_summary.strip()
    m = re.match(r"^#\s*(\S+)", text)
    if m:
        return m.group(1)
    m = re.match(r"^([^\s#|，。]{2,4})", text)
    return m.group(1) if m else ""


def generate_auto_reply(messages, job, config, resume_summary=""):
    """AI 生成自然回复草稿（30-100 字）。messages: [{sender: me|hr, text}] 最近 10 条。

    当 HR 索要简历（普通文本"发一份简历"）→ 生成"答应发送"话术草稿；
    当 Boss直聘 平台"附件简历请求"系统卡片（卡片意图）→ **不生成话术**，
    返回 None + 提示 run send_resume 生成定制简历（参考 BossHunter 设计：
    不点同意按钮，避免覆盖账号附件简历的定制优化）。
    """
    # 检测最近 HR 消息中是否含简历请求卡片意图
    hr_texts = [m.get("text", "") for m in messages if m.get("sender") == "hr"]
    for text in reversed(hr_texts[-3:]):  # 看最近 3 条 HR 消息
        if _looks_like_resume_request_card(text):
            return {
                "intent": "resume_request_card",
                "skip_auto_reply": True,
                "hint": "Boss直聘 平台「附件简历请求」卡片已识别，**不点同意按钮**。",
                "action": f"运行 `chat.py tailor_resume --job-id {job.get('id','')}` 按本岗位 JD 定制简历 docx + 诊断报告",
                "alternative": "也可在聊天窗口直接点【同意】按钮用平台附件简历（但会覆盖账号的定制简历）",
                "tailor_command": f"chat.py tailor_resume --job-id {job.get('id','')}",
                "fast_command": f"chat.py send_resume --job-id {job.get('id','')}（快速版，不读 JD）",
                "platform": "zhipin",
            }
    try:
        import ai as ai_mod
    except ImportError:
        return None
    conv_text = "\n".join([f"{'我' if m.get('sender') == 'me' else 'HR'}: {m.get('text', '')}" for m in messages[-10:]])
    if not resume_summary:
        rp = (config.get("profile", {}) or {}).get("resume_path", "")
        if rp and os.path.exists(rp):
            with open(rp, encoding="utf-8") as f:
                resume_summary = f.read()[:800]
    my_name = _extract_name(resume_summary)
    identity = f"你叫{my_name}" if my_name else "你是求职者本人"
    prompt = f"""你正在手机上和HR微信聊天。HR刚发来一条消息，请以你自己的口吻（{identity}）直接回复，不要提及任何AI助手身份，不要解释，不要前缀后缀。

## 最近对话
{conv_text}

## 我的背景（回复时只能使用这里的信息，不得捏造）
{resume_summary or "（未配置简历）"}

## 岗位信息
- 职位：{job.get('title', '')}
- 公司：{job.get('company', '')}

## 要求
1. 直接回复HR最后一条消息，30-100字，像真人在手机上打字，不要太正式
2. 第一人称，不提及"小禹/AI/助手"等身份，不加"好的，我为你生成"类前缀
3. 不要重复之前已经说过的内容
4. 如果HR在约面试时间，积极配合给出可安排的时间
5. 如果HR在要简历，答应发送并简单说明
6. 不要捏造经历或头衔

你的回复（直接输出，不要加任何标记）："""
    try:
        # 经实测：自动回复也走【聊天小能手】专用智能体（套件设计：每个 SKILL 对应
        # 一个专用智能体，全流程由它完成）。输出经 _normalize_greeting 提取正文。
        import common as common_mod
        import ai as ai_mod
        ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
        assistant_id = ai_cfg.get("assistant_id", "") or config.get("assistant_id", "")
        raw = common_mod.call_assistant(prompt, assistant_id, purpose="auto_reply",
                                        timeout=ai_cfg.get("greeting_timeout_seconds", 180),
                                        name="聊天小能手-自动回复")
        normalized = ai_mod._normalize_greeting(raw) if raw else None
        return normalized if normalized else (raw.strip() if raw and raw.strip() else None)
    except Exception:
        return None


def check_follow_up(job, today=None):
    """投递 N 天没回复 → 建议跟进。job 含 published_at（投递日期）与 status。"""
    try:
        pub = job.get("published_at") or job.get("created_at") or ""
        if not pub:
            return False
        from datetime import datetime
        d = datetime.strptime(str(pub)[:10], "%Y-%m-%d")
        days = (datetime.now() - d).days
        return days >= FOLLOW_UP_DAYS
    except Exception:
        return False


def poll_replies(page, selectors, timeout=30):
    """单次扫描聊天列表页，识别 HR 新回复并做意图分类。

    返回 (new_replies, all_items)。new_replies 每项含：
      hr_name/company/last_msg_text/intent（resume|interview|rejection|normal）
    """
    item_sel = (selectors or {}).get("conversation_item", ITEM_SEL)
    if not item_sel:
        print(json.dumps({"error": "未配置 conversation_item 选择器（聊天小能手无 IM 平台能力）"}, ensure_ascii=False))
        return [], []

    time.sleep(3)  # 等列表渲染（放慢节奏，防风控）

    items = _extract_chat_list(page, selectors)
    all_items = []
    new_replies = []
    for it in items or []:
        item = {
            "hr_name": it.get("hr_name", ""),
            "company": it.get("company", ""),
            "hr_title": it.get("hr_title", ""),
            "last_msg_text": it.get("last_msg_text", ""),
            "is_our_message": bool(it.get("is_our_message")),
        }
        all_items.append(item)
        if item["last_msg_text"] and not item["is_our_message"]:
            item["intent"] = classify_intent(item["last_msg_text"])
            new_replies.append(item)
    return new_replies, all_items

