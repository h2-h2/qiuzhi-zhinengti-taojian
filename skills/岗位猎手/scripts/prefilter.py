# prefilter.py：硬性预筛（三平台按组反转）
# -*- coding: utf-8 -*-
"""
prefilter.py - 硬性预筛（三平台按组反转）

quick_score(job, config, group) -> (0|100, reason)
  顺序：匿名公司 -> deal_breakers -> 实习策略(按组)。薪资不参与硬过滤（薪资仅采集/展示，评分聚焦岗位匹配度）。
实习策略按组反转：
  - group=实习：仅留 实习/管培 岗位（标题含信号），否则拒
  - group=校招/社招：标题含 实习/管培 信号即拒（原语义）
"""

import re

_ANONYMOUS_COMPANY_PATTERN = re.compile(r"^(?:[\u4e00-\u9fff]{2,4})?某.+(?:公司|企业|集团)$")
_INTERNSHIP_KEYWORDS = ("实习", "intern", "internship", "管培")

# 组反转导致的拒绝理由（按组过滤，非硬伤）→ 不丢弃，标记 deferred 移到清单末尾
GROUP_MISMATCH_REASONS = (
    "非实习/管培岗位（实习组仅保留实习）",
    "实习/管培岗位（非实习组排除）",
)


def is_group_mismatch(reason):
    """判断拒绝原因是否为『组反转』（可保留到末尾）而非硬伤（需丢弃）。"""
    return reason in GROUP_MISMATCH_REASONS


def _contains_internship_signal(job):
    title = (job.get("title") or "").lower()
    return any(kw.lower() in title for kw in _INTERNSHIP_KEYWORDS)


def matching_deal_breaker(title, deal_breakers):
    """返回第一个命中标题的排除词；无则 None。"""
    for breaker in (deal_breakers or []):
        if breaker and breaker in (title or ""):
            return breaker
    return None


def quick_score(job, config, group="校招"):
    """硬过滤，返回 (0|100, reason)。100=通过，0=拒绝并给出理由。"""
    profile = config.get("profile", {}) if isinstance(config, dict) else {}
    deal_breakers = profile.get("deal_breakers", []) or []
    title = job.get("title") or ""
    company = str(job.get("company") or "").strip()

    if _ANONYMOUS_COMPANY_PATTERN.search(company):
        return 0, "匿名公司岗位"

    breaker = matching_deal_breaker(title, deal_breakers)
    if breaker:
        return 0, f"触发排除词: {breaker}"

    # 实习策略按组反转
    grp = group or "校招"
    has_intern = _contains_internship_signal(job)
    if grp == "实习":
        if not has_intern:
            return 0, "非实习/管培岗位（实习组仅保留实习）"
    else:
        if has_intern:
            return 0, "实习/管培岗位（非实习组排除）"

    # 不看薪资：薪资不参与硬过滤（仅采集/展示），评分聚焦岗位匹配度
    return 100, "预筛通过"
