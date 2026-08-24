---
name: AutoXiaoyuAI
description: Use this skill when the user wants to browse, search, or download files from the XiaoyuAI (小禹AI中台) knowledge base platform, search file content semantically, list assistants, chat with an assistant, or run a workflow assistant. Triggers include "搜索知识库", "列举文件", "下载文件", "知识库内容", "搜索文件", "关键词查询", "语义搜索", "内容片段", "列举智能体", "智能体列表", "与智能体对话", "智能体问答", "执行工作流", "工作流模式", "browse knowledge base", "download from XiaoyuAI", "小禹AI知识库", "小禹AI文件", "小禹AI搜索", "小禹AI语义搜索", "小禹AI智能体", "小禹AI对话", "小禹AI工作流", or any request involving accessing or managing knowledge base content on the XiaoyuAI platform.
---

# AutoXiaoyuAI

小禹AI平台中知识库浏览、文件搜索与下载、智能体列举、对话与工作流执行工具。零第三方依赖，纯 Python 标准库（工作流相关步骤需 `websocket-client`，已隔离安装）。

## 依赖

- **Python 3**（标准库即可）
- **GetXiaoyuAIToken skill** — 提供共享配置文件 `skills/GetXiaoyuAIToken/assets/config.json`（含 `platform_url` 和 `token`）
- **websocket-client**（仅 step9、step10 需要，已隔离安装到 `scripts/libs/`）

## 工作流规则

### ① 步骤 1 确认配置 — 每次必须先做

**必须先读 `references/step1.md` 确认配置有效**（`platform_url` + `token`）。缺任何一项都提示用户先运行 GetXiaoyuAIToken。

### ② 步骤 2 搜索知识库 — 建议优先执行

执行步骤 3（关键词搜文件）、步骤 4（语义搜内容）、步骤 5（列举文件）前，**建议先执行步骤 2 确定目标知识库范围**，除非用户明确说"搜所有知识库"。详细指引见 `references/step2.md`。

### ③ 步骤 6/7 操作文件 — 基于已确认的文件

步骤 6（下载）和步骤 7（预览）中的 `file_id` **必须来自步骤 3/4/5 的搜索或列举结果**，不可凭猜测或随意取值。

- 想要原始文件 → 读 `references/step6.md`
- 想要解析后的 Markdown 内容 → 读 `references/step7.md`

### ④ 步骤 8 列举智能体 — 确定对话目标

执行步骤 9（与智能体对话）或步骤 10（执行工作流）前，**必须先执行步骤 8 获取目标智能体的 `assistant_id` 和 `assistant_type`**，不可凭猜测。详细指引见 `references/step8.md`。

> **关键判别**：拿到智能体列表/详情后，看 `assistant_type`：
> - `0/1/4` → 用 **步骤 9**（聊天模式）
> - `3` → 用 **步骤 10**（工作流模式，拿完整 Dify 工作流输出）
> - `2` → API 不可直接对话，跳过

### ⑤ 步骤 9 与智能体对话（聊天模式）

适用于 type=0/1/4 智能体，以及 type=3 工作流智能体的**保底问答**（输入提示文本，输出文本回答）。详细指引见 `references/step9.md`。

⚠️ **type=3 走 step9 只能拿到聊天保底回答**（通常是一两句提示性文本，不是真正的工作流输出）。要拿完整的 Dify 工作流结果（ECharts / 报告 / 结构化数据），必须改用 **步骤 10**。

⚠️ **type=4 多智能体路由到 type=3 子智能体时**，自动接力走的是聊天保底模式，拿不到完整工作流结果。如果用户实际想执行的是 type=3 子智能体的工作流，**应直接用 `run_workflow.py --assistant-id <子智能体ID>`** 跳过多智能体那一层。

### ⑥ 步骤 10 执行工作流（工作流模式）

**仅适用于 type=3 工作流智能体**，真正执行底层 Dify 工作流（输入表单字段，输出 ECharts / 报告 / 结构化数据）。当用户想用某 type=3 工作流的"完整功能"（不是聊天兜底）时，必须走 step10。详细指引见 `references/step10.md`。

⚠️ **同一个 type=3 智能体有两种调用方式**：聊天保底（step9，`/chat`，**累积式 answer**）vs 工作流执行（step10，`/workflow/{session_id}/run`，**增量式 token 流 answer**），效果差异极大。

## 步骤索引

| 步骤 | 功能 | 何时读 | 参考文件 |
|------|------|--------|----------|
| 1 | 确认配置 | **操作本skill前必读** | `references/step1.md` |
| 2 | 搜索/列举知识库 | 需要确定知识库范围时 | `references/step2.md` |
| 3 | 关键词查询文件 | 用户要按关键词找文件 | `references/step3.md` |
| 4 | 语义搜索内容片段 | 用户要按语义/自然语言找内容 | `references/step4.md` |
| 5 | 列举知识库文件 | 用户要浏览/列举文件目录 | `references/step5.md` |
| 6 | 生成下载链接 | 已确认目标文件，需要下载原始文件 | `references/step6.md` |
| 7 | 文件预览（Markdown） | 想直接获取解析后的内容，不想下载原始文件；或获取 MD 中嵌入的图片 | `references/step7.md` |
| 8 | 列举所有可访问的智能体 | 用户要找智能体 / 准备与智能体对话 / 准备执行工作流 | `references/step8.md` |
| 9 | 与智能体对话（聊天模式） | type=0/1/4 对话，或 type=3 保底问答 | `references/step9.md` |
| 10 | 执行工作流（工作流模式） | **type=3 工作流真正执行**（输出 ECharts / 报告等） | `references/step10.md` |

## 典型链路

```
简单搜索：步骤1 → 步骤2 → 步骤3 或 步骤4 → 返回结果
浏览下载：步骤1 → 步骤2 → 步骤5 → 步骤6 → 下载原始文件
语义查找：步骤1 → 步骤2 → 步骤4 → 步骤7 → 获取 Markdown 内容
内容分析：步骤1 → 步骤2 → 步骤3/4 → 步骤7 → 获取内容 → LLM 处理
智能体对话（type=0/1/4）：步骤1 → 步骤8 → 步骤9 → 拿到智能体回复
工作流执行（type=3）：     步骤1 → 步骤8 → 步骤10 → 拿到工作流输出（ECharts/报告/结构化数据）

⚠️ 拿到智能体列表后，看 assistant_type 选步骤：
   - 0/1/4 → 步骤9（聊天）
   - 3     → 步骤10（工作流，拿完整 Dify 输出）
   - 4 路由到 3 子智能体 → 直接对子智能体用步骤10（多智能体一层只能拿保底）
```

### 联动场景（前序步骤 ↔ 智能体/工作流）

智能体/工作流需要的 `file_id` / `knowledge_base_id` 必须先用前面的步骤搜出来再传；智能体回复中的 `![](xxx.jpg)` 图片要用预览接口拉取。**详细指引见 `examples/integration_use_cases.md`**：

| 场景 | 联动 |
|------|------|
| 智能体需要 file_id（聊天模式限定文件） | 步骤3/4/5 搜/列举文件 → 步骤9 `--file-id` |
| 智能体需要 knowledge_base_id（限定答案来源） | 步骤2 搜知识库 → 步骤9 `--knowledge-base-id` + `--knowledge-base-only` |
| 工作流表单需要 input_file | 步骤5 列举文件 → 步骤10 `--field input_file=<file_id>` |
| 智能体回复含 `![](file_id/image_id)` 图片 | 步骤7 预览 `--file-id` + `--image-name` 拉真实图片 |
| 工作流返回 ` ```echarts ` 代码块 | 不是图片，需用 ECharts 渲染库（前端展示）|

## 目录结构

```text
skills/AutoXiaoyuAI/
  SKILL.md                              # 本文件（概述 + 工作流规则）
  scripts/
    common.py                           # 公共模块：配置读取、API 请求（POST/GET 双支持）
    search_knowledge_bases.py           # 步骤2 脚本
    search_files.py                     # 步骤3 脚本
    search_content.py                   # 步骤4 脚本
    list_files.py                       # 步骤5 脚本
    generate_download_url.py            # 步骤6 脚本
    generate_preview.py                 # 步骤7 脚本
    list_assistants.py                  # 步骤8 脚本
    chat_assistant.py                   # 步骤9 脚本（聊天模式）
    run_workflow.py                     # 步骤10 脚本（工作流模式）
    libs/                               # 隔离依赖（websocket-client，step9/step10 共用）
  references/
    step1.md                            # 步骤1：确认配置
    step2.md                            # 步骤2：搜索/列举知识库
    step3.md                            # 步骤3：关键词查询文件
    step4.md                            # 步骤4：语义搜索内容片段
    step5.md                            # 步骤5：列举知识库文件
    step6.md                            # 步骤6：生成下载链接
    step7.md                            # 步骤7：文件预览（Markdown）
    step8.md                            # 步骤8：列举所有可访问的智能体
    step9.md                            # 步骤9：与智能体对话（聊天模式，WebSocket）
    step10.md                           # 步骤10：执行工作流（工作流模式，WebSocket）
    xiaoyuai_api_reference.md             # API 接口参考（调试用）
  assets/templates/
    openclaw_agent_config.yaml          # 跨平台部署参考
  examples/
    use_cases.md                        # 使用场景决策树
    scoring_use_case.md                 # 完整评分示例链路
    integration_use_cases.md            # 联动场景：搜索/列举 ↔ 智能体/工作流（含图片处理）
    config.example.json                 # 配置文件示例（运行时配置参考）
```

## 故障排除

| 问题 | 解决方式 |
|------|----------|
| 配置文件不存在 / 缺 token | 先运行 GetXiaoyuAIToken skill |
| token 无效（401） | 重新运行 GetXiaoyuAIToken 获取新 token |
| 语义搜索返回空 | 知识库可能无嵌入模型，改用 `--search-type 3` 关键词检索 |
| 下载链接过期（>3h） | 重新运行 generate_download_url.py |
| `ModuleNotFoundError: websocket` | 重新装：`pip install --target scripts/libs websocket-client` |
| WS 对话返回"获取访问凭证失败" | 检查 token 是否过期；session_id 是否正确 |
| WS 对话返回"获取 session 失败" | session_id 不存在或已失效，重新创建会话 |
| 智能体不回答 | 检查智能体类型：type=2（嵌入第三方）API 不可直接对话；type=4 多智能体若问题不属于子智能体领域会返回"未找到匹配的智能体" |
| answer 字段看起来重复 | **聊天模式**（step9）每帧 answer 是累积式（不是增量），脚本已处理。如自行解析请取最后一帧 |
| 工作流模式 answer 不完整 | **工作流模式**（step10）每帧 answer 是**增量式 token 流**（与聊天模式相反），脚本会拼接所有 status=1 帧。如自行解析请拼接，**不要**取最后一帧 |
| 工作流返回结果是 Markdown + echarts 代码块 | 这是正常输出格式。要拆分用 `--json --split-sections`，会得到 `sections.text` 和 `sections.echarts[]` |
| type=3 智能体返回简短文本（不像工作流输出） | 走的是 step9 聊天保底模式。要真正执行工作流必须用 step10 (`run_workflow.py`) |
| 工作流返回 `invalid_param: file_type in input form must be one of ...` | select 字段值不在 options 内。先 `--show-form` 看可选值 |
| 工作流返回 status=3 / answer 是 JSON 错误 | 服务端执行失败。脚本已解析 message 字段；详细看 `--json` 输出的 raw_frames |
| `获取工作流 {id} 配置失败` | 该智能体不是 type=3 或 workflow_id 不存在 |
