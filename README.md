# 求职智能体套件（qiuzhi-zhinengti-taojian）

一套面向校内学生求职场景的 **智能体（Agent）套件**，运行在「小禹 AI 中台」之上。
它把「找实习 / 校招 / 社招 → 采集岗位 → AI 匹配度评分 → 写简历 → 给 HR 打招呼 → 监测回复」
整条求职链路拆成 7 个可独立使用、也可由主控编排串联的子智能体。

> 本仓库为该套件的**开源代码版**：剔除了作者个人的简历、学号、联系方式、BOSS 岗位清单、
> 作品报告等隐私文件，以及所有 `assets/config.json` 运行时密钥（改为 `config.example.json` 模板）。
> 文档中出现的具体智能体 ID 已脱敏为占位符 `<你的智能体ID>`。

## 套件包含什么

### 1. `skills/` —— 7 个本地 SKILL（核心代码）

| 目录 | 角色 | 说明 |
|------|------|------|
| `求职管家/` | 主控编排 Agent（type=4） | 只路由不干活，按用户意图派发到子 Agent |
| `岗位猎手/` | 采集 + 评分 | 粤就业 / 国家24365 / Boss直聘 三平台采集 → 硬预筛 → AI 评分 → 输出投递清单 → 缺口分析（gap，单平台 ≥20 条软目标） |
| `聊天小能手/` | 招呼语 + 监测 | AI 生成带自审的招呼语、真人节奏逐字发送、HR 回复监测、附件简历请求联动 JD 定制 |
| `简历写手/` | 简历生成 | docx 生成式 → 产出 `.docx` + 同源 Markdown；内置「项目经历修改专家」方法论；方案A：JD 人话版 / 贴合度 ≥30% 改写落回 / 缺口建议两步 HITL / 防虚构硬校验；对齐技术简历标准（个人简介 / 实习条件 / 技能分类 / GitHub 作品集入口 / 学生工作 ≤3） |
| `浏览器向导/` | 浏览器 / 登录态工具层 | 本地工具，不发布为平台智能体 |
| `GetXiaoyuAIToken/` | 取 token 前置 | 走校内 CAS 登录拿中台 token，全套件前置依赖 |
| `AutoXiaoyuAI/` | 中台知识库 / 智能体对话 / 工作流 | 浏览、搜索、列举、下载、预览、对话、Dify 工作流执行 |

每个 SKILL 目录内含 `SKILL.md`（说明）+ `scripts/`（Python 脚本）+ `references/`、`examples/`、`assets/` 等。

### 2. `jsonAgent/` —— 平台智能体导入定义

4 个已导出的平台智能体 JSON（`求职管家.json` / `岗位猎手.json` / `简历写手.json` / `聊天小能手.json`）、
使用说明、以及套件流程图（`.md` + `.svg`）。可在小禹中台直接导入。

### 3. `环境配置.txt`

运行环境、依赖安装、目录结构、关键配置、安全红线的总说明文档。

### 4. 简历写手实战案例（自留痕 · 持续更新）

> 这里只记 SKILL 在真实 BOSS JD 上的产出与自我修复轨迹，便于后续调优回溯。
> 公司名一律脱敏为「某 XX 方向」；不出现作者个人隐私。

| 版本 | 触发场景 | 匹配度 | 关键 SKILL 改动 |
|---|---|---|---|
| v1 / v2 | 某 FDE / AI 交付方向 JD | 0.147（弱相关 · 语义同源但词表缺） | 启发式 3 表扩展：TECH 加飞书/lark/机器人/多维表格/低代码/rpa；ACTION 加拆解/翻译/交付/验证；INDUSTRY 加数字化/客户成功/解决方案/飞书 |
| v3 | 同上 JD · 清单补齐版 | 0.147 | 8 项清单落底稿（个人简介 + 实习条件 + GitHub + 4 分类技能 + STAR + 第②项目 + 学生工作≤3 + 删自我评价）；`_sort_key` 项目组提前到 (0.5, -sc) + 个人简介恒最顶 |
| v4 | 某 agent开发 实习 JD | 0.706（直接匹配） | `_sort_key` 进一步细分：学生工作从 (0.5) 组移到 (3) 组、自我评价移到 (4) 组，与 v3 标准版式「项目→技能→学生工作」一致 |

**校验口径**：每版都过防虚构硬校验（heuristic 路径，因小禹中台偶发 502 走本地）+ 文本层 ≥14 项合规检查。

**保守真实口径**：校章一律用「参与构建（AI 辅助开发）/参与开发（AI 辅助）」，不写「独立开发/主导/全栈」。

> 配套链路：`get_xiaoyu_token.py`（CAS 登录拿中台 token）→ `tailor_resume.py`（JD 改写 + 缺口诊断）→ `generate_resume_docx.py`（生成 docx + 同源 Markdown）。

## 目录结构

```
qiuzhi-zhinengti-taojian/
├── README.md
├── LICENSE
├── .gitignore
├── 环境配置.txt
├── skills/                # 7 个本地 SKILL（见上表）
└── jsonAgent/             # 平台智能体导入定义 + 流程图
```

## 快速开始

1. **准备运行环境**（详见 `环境配置.txt`）
   - Python 3.12+（`pip install playwright python-docx`；`websocket-client` 已自带于各 SKILL 的 `scripts/libs/`，无需另装）
   - Node.js 22+（仅 Boss直聘 / 粤就业 CDP 代理通道 `cdp-proxy.mjs` 需要）
   - 真实安装的 Microsoft Edge 或 Chrome（非 Playwright 内置）

2. **拿中台 token**（全套件前置）
   ```
   先运行 GetXiaoyuAIToken → 弹真实浏览器走校内 CAS 登录 → 自动写入 config.json
   ```
   各 SKILL 的 `assets/config.json` 需要你**自己复制 `config.example.json` 后填写**
   （`assistant_id`、意向城市、关键词等），这些文件已在 `.gitignore` 中忽略，不会提交。

3. **导入平台智能体**（可选）
   把 `jsonAgent/*.json` 导入小禹中台，得到对应的平台智能体；再从「求职管家」入口开始对话。

4. **自检**（无需 token / 登录）
   ```
   python skills/岗位猎手/scripts/collect.py selftest
   python skills/浏览器向导/scripts/wizard.py selftest
   python skills/聊天小能手/scripts/chat.py selftest
   python skills/AutoXiaoyuAI/scripts/search_knowledge_bases.py --keyword 简历
   ```

## 安全红线（贯穿全链路）

- **HITL 登录不可越权**：实名登录只等用户本人，绝不代填密码 / 验证码。
- **默认 dry-run**：投递 / 打招呼须人工逐条确认，绝不自动发送。
- **真实优先**：未给的学历 / 公司 / 项目 / 数据留空或标「待填」，不虚构。
- **防风控节奏**：发送间隔高斯 60–180s、日上限 30、页面停留拉长、5% 随机休息日。
- **隐私保护**：简历仅用于生成 / 评分；登录态不存密码 / Cookie 原文。

## 许可

[MIT](./LICENSE)。代码可自由学习、修改、再发布；但请遵守所在平台的用户协议与学校的合规要求。

---

*本开源版本不包含作者个人隐私数据。如需复现完整求职链路，请按上述「快速开始」自行配置 token 与简历。*
