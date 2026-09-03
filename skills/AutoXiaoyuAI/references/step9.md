# 步骤 9：与智能体对话

通过 WebSocket 与小禹AI智能体对话，获取流式回答。

**支持类型**：
- ✅ `type=0` 聊天助手 — 直接对话
- ✅ `type=1` 交互生成类 — **直接对话正常**；但被 type=4 多智能体路由时，服务端不自动转发，需手动接力（脚本默认自动完成）
- ⚠️ `type=3` 工作流 — 走 step9 只是**聊天保底模式**（一两句提示文本），**拿不到完整工作流结果**。要拿 ECharts/报告等完整输出，必须改用 step10 (`run_workflow.py`)
- ✅ `type=4` 多智能体 — 直接对话；服务端根据子智能体类型自动决定是否中转
- ❌ `type=2` 嵌入第三方 — API 不可直接对话，需第三方应用本身实现

> **判断该用 step9 还是 step10**：先看智能体的 `assistant_type`（步骤8 列举或拉详情）。
> - `0/1/4` → step9
> - `3` → step10（除非你明确只要保底回答）

## 脚本

```
scripts/chat_assistant.py
```

## 依赖

- `websocket-client`（已隔离安装到 `scripts/libs/`，不污染系统）
- 如缺失，重新安装：
  ```bash
  pip install --target scripts/libs websocket-client
  ```

## 用法

### 最简：一次性问答（自动建会话）

```bash
python scripts/chat_assistant.py \
    --assistant-id <智能体ID> \
    --question "你好"
```

会自动创建会话并打印流式回复，最后给出 session_id 便于继续提问。

### 多轮对话（复用会话）

```bash
# 第一轮
python scripts/chat_assistant.py \
    --assistant-id <ID> \
    --question "10万元以下的采购流程？" \
    --name "采购咨询"
# → 输出 session_id

# 后续轮次（用上面的 session_id）
python scripts/chat_assistant.py \
    --session-id <上一步的session_id> \
    --question "需要哪些材料？"
```

### 限定知识库回答

```bash
# 仅从指定知识库回答（需先从步骤2拿到 knowledge_base_id）
python scripts/chat_assistant.py \
    --assistant-id <ID> \
    --question "报销流程" \
    --knowledge-base-id <KB_ID> \
    --knowledge-base-only
```

### 输出格式

```bash
# 默认：流式打印 answer + 步骤进度 + 来源 + 推荐问题（stderr 区分）
python scripts/chat_assistant.py --assistant-id <ID> --question "..."

# 一次性输出（不流式）
python scripts/chat_assistant.py --assistant-id <ID> --question "..." --no-stream

# 安静模式：stdout 只输出 answer 本身，便于管道处理
python scripts/chat_assistant.py --assistant-id <ID> --question "..." --quiet

# 原始 JSON（含 history、source、steps、所有帧）
python scripts/chat_assistant.py --assistant-id <ID> --question "..." --json
```

### 中断正在进行的回答

```bash
# 发送 flag=1，立即断开服务端响应（用于中止流式回答）
python scripts/chat_assistant.py --session-id <ID> --question "..." --abort
```

## 参数

### 目标（二选一，必填）

| 参数 | 说明 |
|------|------|
| `--assistant-id` / `-a` | 智能体 ID。脚本会自动创建新会话 |
| `--session-id` / `-s` | 已有会话 ID（用于多轮对话复用） |

### 问题

| 参数 | 说明 |
|------|------|
| `--question` / `-q` | **必填** 提问内容 |
| `--name` / `-n` | 会话标题（仅在 `--assistant-id` 创建新会话时生效） |

### 答案来源限定

| 参数 | 说明 |
|------|------|
| `--knowledge-base-id` / `-k` | 单个知识库 ID |
| `--knowledge-bases` / `-K` | 多个知识库 ID（空格分隔） |
| `--file-id` / `-f` | 文件 ID |
| `--knowledge-base-only` | 仅从知识库找答案。不传则模型知识兜底 |
| `--prompt-id` | 指令 ID |

### 多轮历史

| 参数 | 说明 |
|------|------|
| `--history-file` | 历史 JSON 文件路径（首次输出的 history 写入文件后，下次传入实现多轮） |

> **注意**：单进程内的多轮对话，直接复用 `--session-id` 即可，不需要手动管理 history。`--history-file` 主要用于跨进程/跨脚本时手动携带历史。

### 多智能体路由（高级）

| 参数 | 说明 |
|------|------|
| `--related-session-ids` | 相关会话 ID 列表。当父多智能体路由到子智能体时传递 |

### 行为控制

| 参数 | 说明 |
|------|------|
| `--abort` | 发送 flag=1 中断服务端响应 |
| `--no-stream` | 不流式打印，等完整结果 |
| `--json` / `-j` | 输出原始 JSON |
| `--quiet` | 只输出 answer 本身（stdout），其他信息走 stderr |

## 输出说明

### 默认模式

- **stdout**：流式 answer 增量（直接呈现给最终用户）
- **stderr**：会话 ID、执行步骤、答案来源、推荐问题、统计、多轮提示

这样 `stdout` 可以直接管道到其他程序，`stderr` 给人看。

### JSON 模式输出字段

```json
{
  "session_id": "2079...",
  "question": "...",
  "answer": "完整答案",
  "history": [[...]],            // 多轮历史，下次请求带上可实现多轮
  "source": [...],                // 引用的知识库来源
  "steps": [...],                 // 执行步骤：术语查询 / 问题优化 / 整理答案
  "message_id": "...",
  "questions": [...],             // 推荐的后续问题
  "status": 2,                    // 1=进行中，2=完成
  "model_amount": null,           // token 消耗
  "frames_count": 203,            // 收到的总帧数
  "raw_frames": [...]             // 所有原始帧（调试用）
}
```

## 协议说明（开发参考）

小禹AI对话接口是 WebSocket，不是 HTTP/SSE：

- **URL**：`wss://.../api/app/at/api/v1/assistant/{session_id}/chat?access-token={token}`
- **消息体**：JSON，含 `question`、`history`、`knowledge_bases`、`knowledge_base_only`、`flag`、可选 `prompt_id` / `related_session_ids`
- **响应帧**：服务端连续推送多条 JSON 帧，每帧都包含 `answer` 字段
- **关键**：**每帧 answer 是完整答案的累积，不是增量**。新的越来越长，最终答案 = 最后一帧的 answer
- **结束信号**：服务端主动关闭 WS 连接（不是某帧的 flag=1，flag=1 是客户端中断信号）

返回帧的关键字段：

| 字段 | 含义 |
|------|------|
| `answer` | **累积式**完整答案（取最后一帧） |
| `steps[]` | 后台执行步骤，含 `id`/`name`/`status`/`result` |
| `history[]` | 问答历史（最后一帧才有完整内容） |
| `source[]` | 知识库引用来源 |
| `status` | 1=进行中，2=完成 |
| `message_id` | 消息 ID |
| `questions[]` | 推荐后续问题 |
| `next_assistant_id` | 多智能体路由目标（type=4 用） |

`steps[]` 的常见步骤：
- `terms_process` 术语查询（如"关联术语27个"）
- `question_optimize` 问题优化（输出优化后的查询）
- `整理答案` 最终答案生成

## 完整链路

```
1. 列举智能体          → 步骤8 → assistant_id
2. (可选) 搜知识库      → 步骤2 → knowledge_base_id
3. (可选) 搜文件        → 步骤3/4/5 → file_id
4. 拿 user_id          → GET /api/as/user/getUserInfo （脚本内部自动）
5. 创建会话            → POST /api/app/at/api/v1/assistant/session/{user_id} （脚本内部自动）
6. WS 对话             → 本步骤
```

## 多智能体（type=4）对话

### 路由规则（实测确认）

| 子智能体类型 | 服务端行为 | 脚本行为 |
|---|---|---|
| **type=0 / type=4** | 服务端自动中转，**在当前 WS 连接返回完整答案** | 一次对话完成，无需接力 |
| **type=1** | 服务端**只返回路由提示**（如"已为您匹配【X】智能体，请按提示填写相关信息…"）+ `next_assistant_id` 字段 | **自动接力**：检测到提示后，自动为子智能体建会话 + 带 `related_session_ids=[父会话ID]` 发起**聊天模式**对话 |
| **type=3**（工作流） | 同上，只返回路由提示 + `next_assistant_id` | **自动接力，但走聊天保底模式**（详见下方⚠️） |

**对调用方完全透明**：默认情况下（`--auto-route` 开），脚本会自动完成所有接力，最终拿到完整答案。

### ⚠️ type=4 → type=3 路由的局限

接力代码走的是聊天 `/chat` 接口（聊天保底模式），**不是工作流 `/workflow/{session_id}/run` 接口**。原因是工作流模式需要 `input[]` 表单字段（如 `file_name`、`file_type`、`input_file` 等），但多智能体场景下用户提的是自然语言问题，没法自动填充表单。

所以 type=4 → type=3 接力拿到的是**保底回答**（一两句提示性文本），**不是真正的 Dify 工作流结果**（拿不到 ECharts/报告等完整输出）。

**如果用户实际想执行 type=3 子智能体的工作流**，应直接跳过多智能体那一层：

```bash
# 步骤1：先看 type=3 子智能体的表单定义
python run_workflow.py --assistant-id <type=3子智能体ID> --show-form

# 步骤2：填表单字段，执行工作流（拿完整结果）
python run_workflow.py --assistant-id <type=3子智能体ID> \
    --field file_name=xxx --field file_type=xxx --field input_file=xxx.pdf
```

### 实测示例

```bash
# 假设「教务教材助手」是多智能体，路由到 type=0「教务制度问答助手」+ type=3「通用教材审阅助手」

# 路由到 type=0（服务端自动，完整答案）：
python chat_assistant.py --assistant-id <多智能体ID> --question "教材选用流程"

# 路由到 type=1（自动接力，完整答案）：
python chat_assistant.py --assistant-id <多智能体ID> --question "<对应子智能体能回答的问题>"

# 路由到 type=3（自动接力，但只是保底文本）：
python chat_assistant.py --assistant-id <多智能体ID> --question "请帮我审阅教材"
# ⚠️ 只能拿到保底回答，拿不到 ECharts 评分图/报告
# 想要完整工作流结果，直接调：
# python run_workflow.py --assistant-id <通用教材审阅助手ID> --field file_name=... --field input_file=...
```

### 接力过程的输出

默认模式（非 JSON）下，接力过程会清晰展示：
```
已为您匹配【通用教材审阅助手】智能体，请按提示填写相关信息…
🔀 接力 1: 路由到子智能体 [通用教材审阅助手] (type=3)
   子智能体 ID: llmai_body_2044271197622104064
   子会话 ID: 2079024806659928064（携带父会话 2079024791539462144）

<子智能体的流式回答...>

📊 统计: 总 470 帧（含 1 次接力）, message_id=...
💡 本次对话经过多智能体接力，最终答案由 [通用教材审阅助手] 给出。
   若要复用最终子会话: --session-id 2079024806659928064
```

JSON 模式下，接力过程记录在 `routing_hops` 字段。

### 关闭自动接力

```bash
python chat_assistant.py --assistant-id <多智能体ID> --question "..." --no-auto-route
```

关闭后，当 type=4 路由到 type=1/3 子智能体时，脚本只返回路由提示 + `next_assistant_id`，需要调用方手动处理。

### 手动接力（高级，一般无需使用）

如果关闭了 `--auto-route` 或想自行编排，type=1/3 子智能体的手动处理流程：

1. 从 JSON 输出的 `next_assistant_id` 拿到子智能体 ID
2. （可选）`GET /api/app/at/api/v1/assistant/{next_assistant_id}` 获取详情
3. 为该子智能体创建新会话：
   ```bash
   python chat_assistant.py --assistant-id <next_assistant_id> --question "..." --json
   ```
4. 用新 session_id 提问，并通过 `--related-session-ids` 传入父会话 ID：
   ```bash
   python chat_assistant.py \
       --session-id <子智能体session_id> \
       --question "..." \
       --related-session-ids <父多智能体的session_id>
   ```
