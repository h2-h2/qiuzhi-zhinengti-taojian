# 步骤 10：执行工作流智能体（工作流模式）

通过 WebSocket 调用小禹AI AI 中台的**工作流智能体**（type=3），真正执行底层 Dify 工作流。

## 何时用 step10 vs step9

| 场景 | 用 |
|------|----|
| type=0 / type=1 / type=4 智能体（聊天、生成、多智能体） | **步骤 9**（聊天模式） |
| type=3 智能体，只想用问答兜底（输入提示，输出文本） | **步骤 9**（聊天保底模式） |
| type=3 智能体，想真正执行 Dify 工作流（输入表单，输出图表/报告/结构化数据） | **步骤 10** ⭐ |

⚠️ **同一个 type=3 智能体有两种调用方式**：
- **聊天保底模式**（step9，`/chat`）：平台兜底返回简短文本回答
- **工作流执行模式**（step10，`/workflow/{session_id}/run`）：真正调用 Dify 工作流，返回完整执行结果（可能是 ECharts JSON、Markdown 报告、表格等）

实测差距：聊天模式几十帧 / 几十字答案；工作流模式 1000+ 帧 / 完整结构化输出。

## 脚本

```
scripts/run_workflow.py
```

## 依赖

- `websocket-client`（与 step9 共享，已隔离安装到 `scripts/libs/`）

## 用法

### 先看某工作流需要填哪些表单

```bash
python scripts/run_workflow.py --assistant-id <ID> --show-form
```

会列出该工作流的所有字段定义（变量名、标签、类型、是否必填、select 的可选值、file-list 的允许类型等）。**强烈建议先跑一次** —— 不同工作流的字段定义差异极大。

### 填表单执行

```bash
# 用 --field key=value 多次传字段（推荐）
python scripts/run_workflow.py \
    --assistant-id llmai_body_2044271197622104064 \
    --field file_name=测试教材 \
    --field "file_type=活页式/工作手册式教材（如项目化、任务驱动型）" \
    --field input_file=2026041611_baz9thomaiyyy_lv0.pdf
```

```bash
# 用 --fields-json 一次性传所有字段（适合自动化）
python scripts/run_workflow.py \
    --assistant-id <ID> \
    --fields-json '{"file_name":"测试教材","file_type":"活页式/工作手册式教材（如项目化、任务驱动型）","input_file":["xxx.pdf"]}'
```

### 复用 session_id 多次执行

```bash
# 第一次（自动建会话）
python scripts/run_workflow.py --assistant-id <ID> --field k=v ...
# → 输出 session_id

# 后续复用
python scripts/run_workflow.py --session-id <上次输出> --field k=v ...
```

### 输出格式

```bash
# 默认：流式打印 answer 增量 + 服务端原始错误（如有）+ 统计（stderr）
python scripts/run_workflow.py --assistant-id <ID> --field k=v ...

# 一次性输出（不流式）
python scripts/run_workflow.py --assistant-id <ID> --field k=v ... --no-stream

# 安静模式：stdout 只输出 answer 本身，便于管道处理
python scripts/run_workflow.py --assistant-id <ID> --field k=v ... --quiet

# 原始 JSON（含所有帧、统计、message_id）
python scripts/run_workflow.py --assistant-id <ID> --field k=v ... --json
```

## 参数

### 目标（二选一，必填）

| 参数 | 说明 |
|------|------|
| `--assistant-id` / `-a` | 智能体 ID（自动创建新会话） |
| `--session-id` / `-s` | 已有会话 ID（多轮复用；同时建议传 `--assistant-id` 以拉取工作流配置） |

### 表单填写（两种方式，可混用）

| 参数 | 说明 |
|------|------|
| `--field KEY=VALUE` / `-F` | 单字段，**可多次传**。`file-list` 类型可用逗号分隔多文件 |
| `--fields-json` | JSON 对象一次性传所有字段（值类型按字段类型自动适配） |

> **混用规则**：`--fields-json` 先解析，`--field` 后补充（同名 `--field` 覆盖 JSON 值）。

### 问题

| 参数 | 说明 |
|------|------|
| `--question` / `-q` | 显式问题文本。不传则自动从表单值拼接：`字段名: 值；字段名: 值` |
| `--name` / `-n` | 会话标题（仅在 `--assistant-id` 模式下生效） |

### 调试 / 查看

| 参数 | 说明 |
|------|------|
| `--show-form` | 只显示该工作流的表单字段定义，不执行 |
| `--strict-required` | 严格校验所有必填字段（默认跳过 `datrix_*` 等前端注入的内部字段） |

### 行为控制

| 参数 | 说明 |
|------|------|
| `--no-stream` | 不流式打印，等完整结果 |
| `--json` / `-j` | 输出原始 JSON |
| `--quiet` | 只输出 answer 本身（stdout） |

### 多智能体路由（高级）

| 参数 | 说明 |
|------|------|
| `--related-session-ids` | 相关会话 ID 列表（被多智能体路由到本工作流时传父会话 ID） |

## 表单字段类型

`GET /api/app/at/api/v1/assistant/workflow/config/{workflow_id}` 返回的 `user_input_form[]` 字段类型：

| 字段类型 | 说明 | `--field` 传值方式 |
|---|---|---|
| `text-input` | 单行文本 | `--field key=值` |
| `paragraph` | 多行文本 | `--field key=值`（支持换行需用 `--fields-json`） |
| `select` | 下拉选择 | `--field key=值`（**必须是 options 之一**） |
| `file-list` | 文件列表 | `--field key=a.pdf,b.docx`（逗号分隔）或 `--fields-json '{"key":["a.pdf","b.docx"]}'` |

### 内部字段（自动跳过）

部分工作流含 `datrix_*` / `sys_*` 等内部字段（前端会自动注入），虽声明 `required` 但服务端不严格校验。脚本默认**跳过这些字段的必填校验**，加 `--strict-required` 可恢复严格模式。

`--show-form` 输出里这些字段会标记为 `🔒内部（前端注入，可跳过）`。

## 输出说明

### 默认模式

- **stdout**：流式 answer 增量（直接呈现给最终用户）
- **stderr**：会话 ID、执行进度、错误信息、统计

### JSON 模式输出字段

```json
{
  "session_id": "2079...",
  "assistant_id": "llmai_body_...",
  "workflow_id": 4,
  "user_id": "admin",
  "input": [
    {"type": "text-input", "key": "file_name", "key_name": "教材名称", "value": "测试教材"},
    {"type": "select", "key": "file_type", "key_name": "教材类型", "value": "活页式..."},
    {"type": "file-list", "key": "input_file", "key_name": "上传...", "value": ["xxx.pdf"]}
  ],
  "question_sent": "教材名称: 测试教材；教材类型: 活页式...",
  "answer": "完整答案（可能是 ECharts JSON / Markdown 报告 / 表格等）",
  "source": [],
  "steps": [],
  "message_id": "2079...",
  "status": 2,
  "answer_at": "2026-07-20 11:22:33",
  "create_at": "2026-07-20 11:22:00",
  "frames_count": 2085,
  "raw_frames": [...]
}
```

### 错误模式（status=3）

服务端执行失败时返回 `status=3`，answer 字段含原始 JSON 错误信息。脚本会：

1. 解析出 `message` 字段并打印友好错误
2. 在 `--json` 模式下输出 `{"error": ..., "frames_count": 1, ...}`
3. 退出码 1

## 协议说明（开发参考）

工作流模式 WS 协议：

- **URL**：`wss://.../api/app/at/api/v1/assistant/workflow/{session_id}/run?access-token={token}&user_id={user_id}`
  - 路径前缀 `/api/app/at`（与聊天模式相同）
  - 比聊天模式多了 `/workflow/` 段和 `user_id` query
- **消息体**：JSON，含 `question`、`input[]`、`llm_model_id`、`workflow_id`、`related_session_ids` 等字段

### input[] 数组格式

```json
"input": [
  {"type": "text-input", "key": "file_name", "key_name": "教材名称", "value": "测试教材"},
  {"type": "select", "key": "file_type", "key_name": "教材类型", "value": "活页式..."},
  {"type": "file-list", "key": "input_file", "key_name": "上传...", "value": ["xxx.pdf"]}
]
```

每个对象的字段：
- `type`：字段类型（连字符形式，如 `text-input`、`file-list`）
- `key`：变量名（来自 `user_input_form[].variable`）
- `key_name`：字段标签（来自 `user_input_form[].label`）
- `value`：用户填写的值（`file-list` 是数组，其他是字符串）

### 响应帧（**工作流模式与聊天模式协议完全不同！**）

| 字段 | 工作流模式 | 聊天模式（step9） |
|------|-----------|---------|
| `answer` | ❌ **增量式 token 流**（每帧是一个 token，需拼接） | ✅ 累积式（取最后一帧） |
| `status` | 1=进行中 / 2=完成 / **3=错误** | 1=进行中 / 2=完成 |
| `steps[]` | 通常为空（不暴露内部步骤） | 含术语查询、问题优化等 |
| `history[]` | 通常为空 | 最后一帧有完整内容 |
| `source[]` | 可能有 | 可能有 |
| `frames_count` | **远多于聊天**（实测 1400~2100 帧 vs 聊天几百帧） | 较少 |
| `answer_at` / `create_at` | 时间戳 | 时间戳 |

### answer 协议（重点）

工作流模式的 `answer` 是**增量式 token 流**，跟聊天模式相反：

```
帧 1 ~ N-2:  {"answer": "<JSON 编码的单个 token>", "status": 1, ...}
              每个 answer 都是 JSON 字符串，需 json.loads 解码出真实文本
              例如 "# 《 测试 教材 》" 这些 token

帧 N-1:      {"answer": "<token 流的合并快照>", "status": 1, ...}
              （长度较大，但脚本会自动跳过避免重复，无需关注）

帧 N:        {"answer": "", "status": 2, ...}    ← 结束信号
```

完整答案 = 把所有 `status=1` 帧的 `answer` 解码后拼接（脚本内部自动完成）。

### answer 的内容形式

工作流模式的最终 answer 通常是一段**包含代码块的 Markdown 文本**，常见结构：

```markdown
# 《XXX》质量评审报告

**总体评分：** 92分 (优秀)
**评审结论：** ...

| 审阅维度 | 得分 | 评语摘要 |
| ... | ... | ... |

1. 编写理念 - 评分：92分
- **详细评语:** ...
- **改进建议:** ...

...

```echarts
{
  "title": {"text": "教材评分情况"},
  "xAxis": {"data": ["编写理念", "体系结构", ...]},
  "series": [{"data": [92, 92, ...], "type": "bar"}]
}
```
```

要拆分报告文本和 ECharts 配置，用 `--split-sections` 开关：

```bash
python run_workflow.py --assistant-id <ID> --field k=v ... --json --split-sections
```

输出会多一个 `sections` 字段：

```json
{
  "answer": "<完整 Markdown>",
  "sections": {
    "text": "<去掉 echarts 代码块的 Markdown 报告>",
    "echarts": ["<ECharts 配置 1>", "<ECharts 配置 2>"]
  }
}
```

## 完整链路

```
1. 列举智能体（筛选 type=3）   → 步骤8 → assistant_id
2. 拿详情（拿 workflow_id 和 llm_model_id） → GET /api/app/at/api/v1/assistant/{id}
3. 拿工作流配置（拿表单定义）   → GET /api/app/at/api/v1/assistant/workflow/config/{workflow_id}
4. 拿 user_id                → GET /api/as/user/getUserInfo
5. 创建会话                  → POST /api/app/at/api/v1/assistant/session/{user_id}
6. WS 工作流执行             → 本步骤
```

> 步骤 2~6 在脚本内部自动完成，调用方只需提供 `assistant_id` 和表单字段。

## 实测示例

### 通用教材审阅助手（workflow_id=4）

字段定义：
- `file_name`（教材名称）text-input，必填
- `file_type`（教材类型）select，必填，5 个枚举值
- `input_file`（上传教材文件）file-list，必填
- `user_tip`（补充说明）paragraph，可选
- `datrix_sysconfig_url` / `datrix_token` / `datrix_assistant_setting` 🔒 内部字段（前端注入）

执行：

```bash
python scripts/run_workflow.py \
    --assistant-id llmai_body_2044271197622104064 \
    --field file_name=测试教材 \
    --field "file_type=活页式/工作手册式教材（如项目化、任务驱动型）" \
    --field input_file=2026041611_baz9thomaiyyy_lv0.pdf
```

返回（2085 帧）：

```
✅ 已创建会话: 2079043080235089920

🚀 开始执行工作流（workflow_id=4, 3 个表单字段）...

<流式 ECharts JSON 输出...>

📊 统计: 2085 帧, message_id=2079043081267621888, status=2
```

最终 answer 是 ECharts 代码块（教材评分雷达图，分数 92/92/92/92/92/92）。

## 常见问题

### `invalid_param: file_type in input form must be one of the following: ...`

select 字段值不在 `options` 内。先跑 `--show-form` 看可选值，复制粘贴。

### `获取工作流 {id} 配置失败`

该智能体可能不是 type=3，或者 workflow_id 不存在。检查 `assistant_type` 必须是 3。

### `该智能体没有关联 workflow_id`

确认走对了接口。type=3 智能体的详情里应该有 `workflow_id` 字段；非 type=3 用 step9。

### answer 是空字符串

可能是工作流执行错误，看 status 字段是否是 3，看 raw_frames 第一帧的 answer 字段。
