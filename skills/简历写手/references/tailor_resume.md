# JD 定制简历（tailor_resume）

> **场景**：Boss直聘 HR 在聊天窗口发起「附件简历请求」系统卡片时，聊天小能手识别后**不点同意按钮**，自动调用本 SKILL 的 `scripts/tailor_resume.py`，抓取该岗位的 JD，做 JD×经历匹配诊断，生成「按岗位定制 docx」+「诊断报告 md」，由用户手动上传新附件后再点同意。

## 设计原则（与「项目经历修改专家」一致）

1. **重组 ≠ 虚构**：所有改写基于真实经历，绝不新增未在原简历中出现的项目、数字、头衔、技术。
2. **JD 关键词对齐**：让每条 bullet 命中岗位关键词，能被 ATS 与 HR 快速匹配。
3. **诚实分层**：JD 与经历不匹配时，标注「掌握 / 熟悉 / 了解」，给学习承诺，不硬编。
4. **绝不自动点同意 / 不自动上传附件**：用户手动操作（HITL）。
5. **dry-run 默认**。

## 流程

```
HR 要简历 → 聊天小能手 monitor 识别卡片 → 不点同意
  ↓
chat.py tailor_resume --job-id X
  ├─ ① jobs.db 读岗位 jd（scrape --enrich-detail 已写入）
  ├─ ② 读基础简历 resume.live.md → JSON data
  ├─ ③ 走 tailor_resume.py 做 JD×经历匹配诊断
  ├─ ④ 应用定制：项目按相关性前置、bullet 关键词对齐
  ├─ ⑤ 硬校验（validate_no_fabrication）
  ├─ ⑥ 生成定制 docx + 诊断报告 md
  └─ ⑦ 提示用户手动上传 → 聊天窗口点【同意】
```

## 双路径诊断

### LLM 路径（有 token）

调用小禹AI中台通用智能体（默认 `llmai_writer_assistant`，与 scorer.py 同款；勿换成聊天小能手专用）。Prompt 强制四段式输出：

```json
{
  "path": "llm",
  "overall_score": 0.36,
  "overall_state": "可迁移",
  "jd_breakdown": {
    "tech": ["python", "django", "flask", "mysql", "redis"],
    "responsibility": ["开发", "构建", "负责"],
    "industry": [],
    "depth": ["1-3年经验", "本科及以上"]
  },
  "sections": [
    {
      "title": "项目经历",
      "relevance": "直接匹配",
      "bullets": [
        {"text": "...", "state": "直接匹配", "score": 0.7, "action": "前置", "rewritten": "...", "reason": "..."},
        ...
      ]
    }
  ],
  "tailoring_plan": {
    "section_order": ["教育背景", "项目经历", "技能证书", "自我评价", "校园经历"],
    "highlights_to_lead": ["..."],
    "keywords_to_align": ["Python 后端", "REST API", "MySQL", "Redis"]
  },
  "fabrication_check": "已确认：所有改写均基于简历真实经历，未未新增项目/数字/头衔/技术（原则⑦）"
}
```

输出做半 JSON 容错（参考 scorer.py `_parse_score_response`）：

1. 标准 JSON → 直 parse
2. Markdown 代码块 ```json ... ``` → 截取解析
3. 截取首 `{` 到末 `}` 解析

### 启发式路径（无 token / LLM 失败时）

无中台 token 或 LLM 调用失败时降级：

1. **关键词提取**：
   - 技术词：来自内置词典 `TECH_KEYWORDS`（Python/Java/Go/Django/Flask/MySQL/Redis/Docker/...）
   - 动作词：`ACTION_KEYWORDS`（负责/主导/搭建/优化/...）
   - 行业词：`INDUSTRY_KEYWORDS`（互联网/电商/金融/AI/...）
2. **短拉丁词词边界**：≤3 字符的纯拉丁词（go/c/r/vue）必须 `\b` 边界，避免「go」误匹「构建」、「c」误匹一切。
3. **区间年限**：先抓 `N-M 年` 区间，再抓单 `N 年`。
4. **bullet 打分**：技术词 +2，动作词 +1，行业词 +1，按 Jaccard-like 比例归一化到 [0, 1]。
5. **状态分档**：≥0.35 直接匹配 / ≥0.15 可迁移 / ≥0.05 弱相关 / <0.05 无关。

## 应用定制（重组 + 贴合改写落回，不虚构）

- **教育背景** 固定首位（共识）
- **项目 / 工作 / 校园** 按相关性降序
- **技能** 紧跟项目之后
- **自我评价 / 个人优势** 固定结尾

应用细节：
- section 顺序重组 + **bullet 级改写落回（v2 新增）**：LLM 诊断的 `rewritten` 字段在
  `score ≥ rewrite_min_score`（默认 0.30，即「贴合度≥30% 的优化对象」）、状态∈(直接匹配/可迁移/弱相关)、
  且动作非「裁剪/删除」时被采纳写回 docx——真正优化贴近 JD 的内容，而非只重排。
- **改写防虚构拦截**：采纳前对 rewritten 做轻扫（`_looks_new_tech`），若引入原简历没有的
  技术词/数字 → **拒绝该条改写**、保留原文并记入 `rewrite.refused`，杜绝模型新编措辞进简历。
- 定制 docx 由 `generate_resume_docx.py` 用重组后的 data 生成（同一渲染管线）。
- JD 中的岗位名称若未在简历 `求职意向` 体现，会回填推断（如「后端开发」「AI开发」）。

## JD 人话版（humanize，v2 新增）

- LLM（有 token）：把 JD 逐句翻成大白话 + 提取 日常做什么 / 硬性要求 / 加分项 / 经验门槛 / 注意点。
- 启发式降级（无 token / LLM 失败）：按 4 维词表归纳成「行业 + 技术栈 + 年限」一句话，
  **诚实标注非逐句翻译**，绝不让用户误以为是精确解读。
- 结果写入诊断报告「## JD 人话版」段，随 `--json` 输出到 `humanized_jd` 字段。

## 缺口补充建议（suggest_gaps，v2 新增）

- **确定性词差集**（无需 token、两次运行结果稳定）：JD 技术词 − 简历全文词 → 技术缺口；
  另加 经验深度缺口（JD 写年限/高级而简历无工作佐证）与 行业词缺口。
- 每条缺口给出：为什么缺 / 建议补什么（配「应届生 1-2 周可完成」的具体小项目 hint）/
  可直接粘贴的 bullet 模板（带『待如实补充后填写』占位）。
- **两步 HITL 并入**：`-i` 交互式选择编号（或 `--add-confirmed 1,2` 批量）→ 模板并入 docx
  对应 section → 校验中按 `confirmed_texts` 放行并单列 `confirmed_additions` 追溯。
  并入项带占位符，**投递前必须换成真实内容**——绝不无确认自动加经历。

## 硬校验（绝不虚构）

`validate_no_fabrication(original, new, confirmed_texts=None)` 检查：

1. **数字一致性**：新简历出现的数字必须全部在原简历中出现（过滤页码 1-5）。新增 → 报错。
2. **技术词一致性**：原简历未出现的技术词不得新增（按 `TECH_KEYWORDS` 词典扫描）。新增 → 警告（不阻断，但提示人工复核）。
3. **人工确认放行**：用户确认并入的缺口模板（`confirmed_texts`）拼进检测基——其引入的新词/新数字
   不再告警（等效「已人工确认为真实将补写的经历」），并入项在报告中单列，供投递前人工复核。

> ⚠️ 该校验是**保守策略**：有嫌疑即报错，不赌「改写合理」。任何可疑改动都让人工定夺。

## 输出

| 文件 | 内容 |
|------|------|
| `data/tailored_resume_<job_id>.docx` | 定制 docx（同 `generate_resume_docx.py` 版式：通用款式1 单栏淡蓝） |
| `data/tailored_resume_<job_id>_diagnosis.md` | JD 诊断报告（4维拆解 + 经历打标表 + 定制方案 + 校验结果） |

诊断报告格式（示例）：

```markdown
# JD 匹配诊断报告

**岗位**: AI 后端开发实习生 @ 某互联网公司  
**城市**: 广州  
**诊断路径**: heuristic  
**总体匹配度**: 0.36 (可迁移)

## JD 四维拆解
- **技能点**: python / django / flask / mysql / redis
- **职责**: 开发 / 构建 / 负责
- **经验深度**: 1-3 年

## 经历匹配诊断（逐条）
### 教育背景（相关性: 可迁移）
- **弱相关** (`0.05`) 广东水利电力职业技术学院...
- **可迁移** (`0.16`) ▪ 主修课程：Python 编程、机器学习、深度学习...

### 项目经历（相关性: 直接匹配）
- **直接匹配** (`0.37`) ▪ 负责 7 个 SKILL 组件的编排与系统集成...

### 校园经历（相关性: 无关）

## 定制方案
- **章节顺序**: 教育背景 → 项目经历 → 技能证书 → 自我评价 → 校园经历
- **JD 关键词对齐**: Python 后端 / REST API / MySQL / Redis

## 贴合内容自动改写（≥30% 贴合 bullet 优化落回）
- **已改写落回 docx**: 1 条
  - 「负责 7 个 SKILL 组件的编排与系统集成」 → 「主导 7 个 SKILL 组件的编排与系统集成（FastAPI 服务编排）」

## 缺口补充建议（按 JD 建议你补什么）
- **[1] docker**（tech·待确认）
  - 为什么缺：JD 明确要求「docker」，当前简历全文未出现该技能…
  - 建议补法：做一个用到 docker 的小练习/课程项目（1-2 周量级）…
  - 参考写法：`使用 docker 完成一个小项目（如：把服务容器化 + docker-compose 编排），（待如实补充后填写）`

> 启发式（无 LLM）：仅做技术词/动作词/行业词重叠打分
```

## CLI 用法

```bash
# 工作目录：skills/聊天小能手/
python scripts/chat.py tailor_resume --job-id X                    # 自动从 jobs.db 抓 JD（默认带 JD 人话版）
python scripts/chat.py tailor_resume --job-id X --no-llm           # 强制启发式
python scripts/chat.py tailor_resume --job-id X --no-humanize      # 跳过 JD 人话版
python scripts/chat.py tailor_resume --jd-text "..." --out-docx ..  # 手传 JD
python scripts/chat.py tailor_resume --job-id X --no-tailor        # 跳过 JD 定制（等价 send_resume）
# —— 缺口建议两步 HITL（先读第一轮 gap_suggestions 编号，再并入）——
python scripts/chat.py tailor_resume --job-id X --add-confirmed 1,2

# 独立调用（不经过 chat.py）
python ../简历写手/scripts/tailor_resume.py \
  --job-id X --resume-md ../岗位猎手/assets/resume.live.md \
  --out-docx tailored_resume.docx --out-report tailored_resume_diagnosis.md --json
# 交互式两步确认：展示诊断+缺口清单 → 输入编号/a/n → 再生成
python ../简历写手/scripts/tailor_resume.py --job-id X -i
# 调整改写落回门槛（默认贴合度 ≥0.30）
python ../简历写手/scripts/tailor_resume.py --job-id X --rewrite-min-score 0.40
```

## 与 `send_resume` 的关系

| 命令 | 是否读 JD | 输出 | 适用场景 |
|------|----------|------|----------|
| `chat.py send_resume --job-id X` | ❌ | 基础 docx | 快速版 / JD 缺失时的兜底 |
| `chat.py tailor_resume --job-id X` | ✅ | 定制 docx + 诊断 md | **HR 要简历时推荐** |

两者**不互斥**：可同时存在，用户按需选择。`tailor_resume --no-tailor` 等价于 `send_resume`。

## 失败回退策略

| 情况 | 处理 |
|------|------|
| jobs.db 无该 job_id | 报「未找到岗位」，退出码 1；提示先跑 `collect.py scrape -p zhipin` |
| jobs.db 有岗位但 `jd` 字段为空 | 报「未 enrich」，提示加 `--enrich-detail` 重 scrape 或手传 `--jd-text` |
| 简历 markdown 不存在 | 报「未找到简历」，提示先跑 `简历写手/generate_resume_docx.py --output-md` |
| LLM 调用失败 / 返回空 | 自动降级启发式，不报错 |
| 启发式 + LLM 都失败 | 仍输出 docx（基础版）+ warning |
| 硬校验失败（检测到新增数字/技术词） | 仍生成 docx，但 JSON 输出 `validation.issues` 列出嫌疑项；不阻断（用户定夺） |

## 限制

1. **JD 质量依赖**：scrape 时未 enrich 的岗位没有 JD，只能跑基础版。
2. **LLM 路径有额度成本**：每次定制调用一次中台，频繁使用请注意。
3. **bullet 改写**：当前版本默认不把 LLM 的 `rewritten` 写入 docx（保守）；如需开启，加 `--apply-rewrites` 开关（待实现）。
4. **简历附件上传**：本 SKILL 不自动上传附件到 Boss直聘。用户需手动：登录 Boss → 我的 → 附件简历 → 替换为新 docx → 回聊天窗口点【同意】。

## 与其他 SKILL 的协作

| 触发方 | 提供 | 本 SKILL 消费 |
|--------|------|--------------|
| 岗位猎手 `scrape --enrich-detail` | jobs.db 的 `jd` 字段 | 抓 JD 做诊断 |
| 简历写手 `generate_resume_docx.py --output-md` | resume.live.md | 解析为基础 data |
| 聊天小能手 `monitor` | resume_request_card 意图 | 提示运行 tailor_resume |
| 用户 | `--jd-file` / `--jd-text` | 兜底覆盖 jobs.db 的 JD |

## 依赖

- Python 3 + python-docx
- 小禹AI中台 token（仅 LLM 路径需要，启发式无需）
- `requests` 等 stdlib（无第三方硬依赖）

## 故障排除

| 问题 | 解决 |
|------|------|
| `tailor_resume.py` 未找到 | 确认套件 7 目录平级部署：`智能体开发大赛-求职智能体套件-SKILL包/简历写手/scripts/tailor_resume.py` |
| 中台 LLM 返回为空 | 加 `--no-llm` 走启发式；或重跑 `GetXiaoyuAIToken` |
| 诊断报告「无关」过多 | JD 关键词过窄或简历过简——按「⑦ 岗位缺口补全」先补简历 |
| 硬校验 issues 列表非空 | 打开诊断报告，人工复核「新增的数字/技术词」是否真的虚构；接受则保留 docx，拒绝则改回基础版 |
| 评分（heuristic）整体偏低 | 简历与 JD 行业/职能差异大——按 ⑥ 类不匹配的对策，用抽象通用能力 + 关联桥句式 |