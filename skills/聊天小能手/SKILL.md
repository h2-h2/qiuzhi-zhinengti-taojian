---
name: 聊天小能手
description: AI生成带自审的招呼语、真人节奏逐字发送（高斯节流/时间窗/日上限）、HR回复监测。当用户要给目标岗位打招呼、生成招呼语、自审招呼语、监测HR回复时使用（主要适配Boss直聘类IM平台，无IM平台诚实报告）。安全：发送默认dry-run、绝不自动投递；招呼语严禁捏造经历。
---

# 聊天小能手（chat-pro）

## 套件依赖简表

套件 7 目录须平级部署、目录名一字不差（脚本间通过 `skills/<目录名>/...` 互相查找 token / 登录态 / jobs.db）；完整全景见「求职管家」SKILL.md。

| 目录 | 方向 | 说明 |
|---|---|---|
| `求职管家` | 上游 | 主控路由打招呼/监测需求到本 SKILL |
| `岗位猎手` | 依赖 | 读其 `data/jobs.db` 取岗位；send/monitor 走其 CDP 代理（端口 3456） |
| `浏览器向导` | 依赖 | 读其 `browser_state.json` |
| `简历写手` | 关联 | 招呼语引用其落盘的 `../岗位猎手/assets/resume.live.md` |
| `GetXiaoyuAIToken` | 前置 | 招呼语生成/自审前先跑拿 token |
| 小禹平台话术知识库 | 弹药 | 话术语料在小禹平台（`ai.knowledge_base_id`，见 `assets/config.json`，调用时注入），按场景取模板 |

> **首次使用顺序：先 GetXiaoyuAIToken 拿 token → 岗位猎手采集出 approved 岗位 → 本 SKILL 打招呼。**

## 平台要点（结论）

- **全流程走本 SKILL 专用智能体** `llmai_body_<部署ID>`（生成/自审/自动回复）：greet 输出「招呼语草稿 + 自审报告」报告格式；`_normalize_greeting` 提取「招呼语/话术草稿」标题后的引用块正文；`_parse_review` 兼容 `evaluation` JSON（`average_score/feedback.weaknesses/improvement_suggestions`）。
- **send/monitor 一律走岗位猎手 CDP 代理通道**（`岗位猎手/scripts/cdp_client.py` + `runtime/cdp-proxy.mjs`，端口 3456）——**禁止 Playwright 直连**（直连带自动化特征会被检测：页面跳转时 `evaluate` 抛 `Execution context destroyed`、空白页）。遇空白页按「岗位猎手」FAQ 处置：换时段/网络重试，或日常浏览器先登录再以 9222 打开同一配置目录，放缓节奏重试。
- **zhipin 聊天前置**：必须先完善在线简历，否则跳 `/web/geek/guide` 引导页（用户手动完成）。
- **聊天页发送**：先**完整鼠标事件链**（pointerdown→mousedown→pointerup→mouseup→click）点击 `.friend-content` 切详情；输入框 `.chat-input`（contenteditable，须 CDP trusted input），`.btn-send` 发送。
- **send 多岗位选择**：无 `--ids` 时列出所有 ready 岗位（编号+标题+公司）交互选择；`--ids "id1,id2"` 直接指定。
- **monitor**：扫描聊天列表 → 意图分类（`resume`要简历/`interview`约面试/`rejection`拒绝/`normal`普通/`resume_request_card`平台简历请求卡片）→ 非拒绝类生成 AI 回复草稿（30-100 字）→ 投递 N 天无回复建议发跟进。**简历请求卡片**（Boss直聘 平台特性）识别后不生成话术草稿、不点同意按钮，提示运行 `chat.py send_resume --job-id X`。

## 简介

AI 生成带自审的招呼语，真人节奏逐字输入、高斯节流发送，轮询监测 HR 回复；无 IM 聊天能力的平台（粤就业 / 国家24365）诚实返回"该平台无聊天能力"。

## 开场白（约100字）

我是聊天小能手。负责帮你生成自然、有差异化的打招呼语，并像真人一样逐字输入、按节奏发送，还会盯着 HR 的回复。每条消息发送前都会请你确认。如果平台没有聊天功能，我会老实告诉你，绝不硬来。

## 安全红线

1. **招呼语自审**：生成 50-150 字；自审"自然度/相关性/差异化"各 1-10，`avg>=7.0` 通过，否则 critique 回填重生成（max_iterations=2）；**严禁捏造经历**、严禁把 JD 当自己经历、严禁含隐私信息。
2. **真人化输入**：逐字符 `25+rand(0,45)ms`、标点再 `+70ms`。
3. **发送节奏**：间隔高斯 `mean=120s/std=30s`（区间 60-180）；5% 概率额外 `+2~5s`；突发惩罚 `15s≥3次 +1.2~2.8s`、`45s≥6次 +4~7s`；打招呼前浏览岗位 `15-30s`；5% 随机休息日；时间窗 `09:00-18:00`（见 `assets/config.json → throttle.send_windows`，可按需调整）；**日上限 30**。
4. **错误退避**：连续失败 `60/120/1800s`，连续 3 次立即停止（防风控）。
5. **空页检测**：title 含"访问的页面不存在"/body 含"Oops!" → 判定 `job_page_unavailable`，不硬发。
6. **绝不自动投递**：`send` 默认 **dry-run**，必须 `--yes` 且处于时间窗内才真正发送。
7. **浏览器获取**：本 Skill 只 CDP 附着已打开的调试浏览器；未检测到调试端口时输出提醒消息——"为了您的信息安全，请自行打开浏览器。附：https://www.zhipin.com/"（网址见 `chat_selectors.<platform>.manual_open_url`）。**自动打开浏览器由「岗位猎手」负责**（系统命令启动真实 Edge/Chrome，无自动化特征）；也可双击 `岗位猎手/一键打开调试浏览器.bat` 手动打开。
8. 登录态来自「浏览器向导」共享 `browser_state.json`（不代填密码/验证码）。

## 部署与安装（首次使用必做）

1. **平级放置**：套件 7 个目录整体放同一 skills 根目录（见「求职管家」SKILL.md 套件全景），目录名一字不差——本 SKILL 运行时动态加载 `岗位猎手/scripts/cdp_client.py` + `runtime/cdp-proxy.mjs`（send/monitor 走 CDP 代理），岗位猎手目录缺失会直接报错。
2. **装依赖**：`pip install playwright python-docx`（websocket-client 已自带）；CDP 代理通道需 **Node.js 22+**。
3. **config 环境配置（`assets/config.json`，AI 运行方按需自动补全）**：
 - `ai.assistant_id`：招呼语生成/自审/自动回复走的中台智能体 ID（默认专用 `llmai_body_<部署ID>`，勿换通用）；
 - `throttle`：发送节流参数（`send_windows` 时间窗默认 09:00-18:00、`daily_limit` 日上限 30、高斯间隔等），按需调整；
 - `chat_selectors.<platform>`：各平台聊天页选择器（改 JSON 不改码）；
 - `profile`：简历引用（招呼语自动引用简历信息）。
 - 以上字段缺省即有合理默认值，**无 token / 无简历时诚实报错，不伪造**。
4. **验证**：`python scripts/chat.py selftest` 输出 PASS 即本 SKILL 可用；全套件验证见「求职管家」SKILL.md 部署小节。
5. **token 前置**：生成/自审须先 `GetXiaoyuAIToken` 拿 token。

## 常见问题（FAQ）

| 问题 | 处理 |
|---|---|
| 提示 `playwright not installed` | `pip install playwright` 后重试（不需要 `playwright install chromium`） |
| 报"未找到小禹AI token" | 先运行 `GetXiaoyuAIToken`（token 会过期，可配每小时自动续期） |
| **发送/打开聊天页空白、evaluate 失败** | 走了 Playwright 直连或被平台风控 → **直接按「岗位猎手」SKILL.md「常见问题」处置**：换时段/网络重试；或用户日常浏览器先手动登录再以 9222 打开同一配置目录（走 CDP 代理通道），并放缓节奏重试 |
| 跳转 `/web/geek/guide` 引导页 | Boss直聘强制先完善在线简历（账号级限制）→ 用户手动完成引导后重试 |
| 聊天页没有输入框 | 须**完整鼠标事件链**（pointerdown→mousedown→pointerup→mouseup→click）点击 `.friend-content` 切详情；输入框是 `.chat-input` contenteditable，须 CDP trusted input |
| `send --yes` 未发送 | 检查时间窗（09:00-18:00）与日上限（30）；窗口外仅拦截真实发送，dry-run 预览不受限 |
| 无 `approved`/`ready` 岗位 | 先让「岗位猎手」采集并 `confirm` 出 approved 岗位（本 SKILL 读其 `data/jobs.db`） |

## 依赖

- Python 3 + Playwright（附着已调试浏览器，`pip install playwright`）。
- 浏览器由用户手动以 `--remote-debugging-port=9222 --remote-allow-origins=*` 打开并登录Boss直聘。
- 小禹AI中台 token：先运行 `GetXiaoyuAIToken`；`assets/config.json` 配置 `ai.assistant_id`（生成/自审用）。

## 用法

```bash
# 工作目录：skills/聊天小能手/
python scripts/chat.py greet -p zhipin # 为 approved 岗位生成招呼语（含自审）→ ready
python scripts/chat.py review --text "你好，我对这个岗位很感兴趣…" # 单条自审打分
python scripts/chat.py send -p zhipin # dry-run：预览将发送的清单
python scripts/chat.py send -p zhipin --yes # 真实发送（时间窗内 + 日上限内）
python scripts/chat.py send -p zhipin --job-id XXX --text "…" --yes --force
python scripts/chat.py send_resume --job-id XXX # 按岗位生成定制简历 docx（纯本地，不点同意按钮）
python scripts/chat.py monitor -p zhipin # 单次扫描新回复（外部循环调用）
python scripts/chat.py selftest # 归一化/自审解析/节流/打字节奏自检
```

> **send_resume（Boss直聘 简历请求卡片处理）**：Boss直聘 的"要简历"是平台系统卡片（"我想索要一份您的附件简历，您是否同意" + 拒绝/同意按钮），**不是 IM 文本**。monitor 识别到卡片后**不点"同意"按钮**（点同意会用账号旧附件简历，覆盖按岗位定制的优化），提示运行 `chat.py send_resume --job-id X` 按岗位生成定制简历 docx（纯本地生成，输出路径 + 提示手动发送）。状态流转：识别卡片 → `resume_requested`（history 记录）→ 用户手动发送完成 → `resume_sent`。

## 协作

- 岗位来源：读「岗位猎手」`data/jobs.db`（`approved` → greet 后置 `ready`+招呼语 → send 后置 `sent`）。
- 浏览器/登录态：读「浏览器向导」`browser_state.json`（debug_port）。
- 平台聊天选择器：`assets/config.json → chat_selectors.<platform>`（改 JSON 不改码）。
- **简历（我是谁）**：读「岗位猎手」共享简历 `../岗位猎手/assets/resume.live.md`（`config.profile.resume_path`）——招呼语/自动回复的身份与经历全部来自这份**真实简历**（由简历写手 `--output-md` 落盘），无简历则诚实报错不生成；自动回复从简历首行提取姓名（如"你叫{姓名}"），**不写死固定人设**。
- **HR 要简历（附件简历请求卡片）→ tailor_resume**：按本岗位 JD（jobs.db 已 enrich）跑「简历写手/scripts/tailor_resume.py」做 JD×经历匹配诊断（项目经历修改专家方法论），生成定制 docx + 诊断 md；纯本地、不点同意、**不自动上传**（避免覆盖用户已上传的附件），用户手动上传新 docx 后再点同意。输出 JSON 含 `humanized_jd`（JD 人话版）/`gap_suggestions`（缺口补写建议编号）/`rewrite`（贴合内容改写落回统计）——**两轮 HITL**：第一轮先给用户看建议 → 用户确认编号后第二轮 `chat.py tailor_resume --job-id X --add-confirmed 1,2` 并入重新生成；确认并入的模板带『待如实补充』占位，须用户补真实内容后再投递。
- **招呼语逐字引用**：项目名/数字/公司名必须逐字引用简历原文，简历未提及的(项目/数据/头衔)一律不得出现，禁止改写数字/虚构经历（中台 3.txt 已设为【硬性】约束）。

## 沟通规则

> 话术取用：招呼语/回复生成时，从**平台已绑定的话术知识库**按沟通阶段取模板风格再微调（经历/项目名/数字必须来自简历原文）——**不凭空编造、不照抄不改**。

- **话术公式**：身份 + 意向岗位 + 到岗时间 + 每周出勤 + 简历已发送；70-120 字、手机一屏内。
- **一问一答**：HR 问一个，答完最多追加 1 个问题，不连环发问/刷屏。
- **及时回复**：30 分钟内回；优先答硬性条件（到岗时间/每周几天/实习时长）。
- **发送时机**：工作日 10:00-11:30、14:30-17:00；避开午休与 21 点后；周末不轰炸。
- **避雷黑名单**：不空发"你好/在吗"；不写几百字小作文；不先问薪资；不连续刷 3-5 条；不夸大造假经历；约好面试不失联；不复制同一条话术群发不提岗位。
- **跟进策略**：首句 24h 无回复发一条简短跟进，最多 2 次，不回即放弃换公司；已读不回是常态，不内耗。
- **面试红线**：不在聊天框辩岗位/薪资；不卑微不傲慢，不说"可以不要工资"；不同时约多个面试后失联；没拿 offer 不口头承诺。
- **自审与发送**：招呼语 50-150 字，自审 avg≥7.0 通过，否则 critique 回填重生成（最多 2 次）；发送默认 dry-run，`--yes` + 时间窗内才真发。
