# 小禹AI中台 API 接口参考

本文档记录 AutoXiaoyuAI skill 使用的小禹AI中台 API 接口。

## Token 有效性检测

```
GET {platform_url}/api/as/user/getUserInfo
Header: Access-Token: {token}
```

⚠️ **不要用 `/api/as/server/version`**，该接口无需有效 token 即可返回 200，无法检测 token 真实有效性。

- `code: 200` 且有 `result`（含用户信息）→ token 有效
- `code: 401` → token 已失效

## 搜索知识库

```
POST {platform_url}/api/app/at/api/v1/knowledge-bases:search
Header: Access-Token: {token}
Content-Type: application/json
```

请求体（全部选填）：

| 字段 | 类型 | 说明 |
|------|------|------|
| keyword | string | 搜索关键词 |
| page | int | 页码 |
| page_size | int | 每页条数 |
| order_by | string | 排序字段 |
| desc | bool | 是否倒序 |
| list_my | bool | 只列自己的 |
| with_file_nums | bool | 包含文件数量 |
| with_user_info | bool | 包含用户信息 |
| user_id | string | 指定用户 |
| target_user_id | string | 目标用户 |
| list_type | int | 列表类型 |

**注意：** 实测需要 `list_my: true` + `page_size` + `page` 才能返回结果。

返回关键字段：`knowledge_base_id`, `knowledge_base_name`, `description`, `total_words`, `join_user_total`

## 列出知识库文件

```
POST {platform_url}/api/as/file/listLink
Header: Access-Token: {token}
Content-Type: application/json
```

请求体：

| 字段 | 类型 | 说明 |
|------|------|------|
| parentId | string | **必填** 知识库ID或文件夹ID |
| sortBy | string | `name` / `lastTime` / `filesize`，可加 `,0` 倒序 `,1` 正序 |
| withPathName | string | `"true"` 显示路径名 |
| mode | int | 模式 |

递归钻取：传知识库 ID 看顶层，传文件夹 ID 看子目录。

返回关键字段：`file_id`, `filename_KeywordIkPinyin`, `file_size`, `file_type`, `ext`, `isdir`, `parent_id`, `mediaInfoTable`

## 获取文件下载链接

```
POST {platform_url}/api/as/file/initFileDownload
Header: Access-Token: {token}
Content-Type: application/json
```

请求体：

| 字段 | 类型 | 说明 |
|------|------|------|
| fileId | string | **必填** 文件ID |
| status | int | **必填** 0=原文件，1=转码文件，-1=由配置获取 |

返回：`fileName`, `signatureUrl`（临时签名链接，有效期 3 小时）, `file_size`, `file_type`

**注意：** 下载地址走独立的存储端口（如 50001），不是 API 端口。

## 搜索知识库文件（关键词查询）

根据关键词在知识库中模糊或精准查询文件。

```
POST {platform_url}/api/as/file/publicSearch
Header: Access-Token: {token}
Content-Type: application/json
```

请求体：

| 字段 | 类型 | 说明 |
|------|------|------|
| secondKeyword | array | 搜索关键词组，每项含 `keyword`（关键词）和 `key`（6位随机数字+小写字母） |
| fileType | array[string] | 文件类型过滤：`0`其他 `1`图片 `2`文档 `3`音频 `4`视频 |
| sort | int | 排序方式：`0`默认 `1`上传时间↓ `2`上传时间↑ `3`文件大小↓ `4`文件大小↑ |
| page | int | 页码 |
| pageSize | int | 每页条数 |
| lParentIds | array[string] | 父级ID（知识库或文件夹），空数组=搜索所有可见知识库 |
| isPrecise | int | `1`模糊查询（按空格拆分关键词，配合 newWords） / `0`精准查询（整词匹配） |
| onlyknowledgeBase | bool | `true` 仅查知识库文件；配合 lParentIds 限定范围 |
| newWords | array[string] | 模糊检索时按空格拆分的关键词数组；精准时传整个关键词 |

返回关键字段：`file_id`, `filename_KeywordIkPinyin`, `ext`, `file_size`, `file_type`, `isdir`, `link.fullpathName`, `link.parent_id`, `description_KeywordIkPinyin`

## 语义查找文件内容片段（向量检索）

基于语义在知识库中查找文件的内容片段。

```
POST {platform_url}/api/app/at/api/v1/llm/file-phase:search
Header: Access-Token: {token}
Content-Type: application/json
```

请求体：

| 字段 | 类型 | 说明 |
|------|------|------|
| query | string | **必填** 检索关键字（自然语言） |
| top_n | int | 返回切片数 |
| knowledge_bases | array[string] | 知识库ID数组（**必填**，不传会返回空） |
| score_threshold | float | 分数阈值 [0,1)，低于此分数的结果被过滤 |
| files | array[string] | 文件ID数组（需同时传 knowledge_bases） |
| rerank_model_id | string | 重排序模型ID，默认值 `default_model_id_reranker` |
| search_type | int | 检索类型：`0`默认 `1`混合检索 `2`向量检索 `3`关键词检索 |
| fulltext_ratio | float | 混合检索时全文检索占比（默认0.5） |

返回关键字段：`content`（匹配的文件内容切片）, `score`（相关度分数）, `file_id`, `file_name`, `knowledge_base_id`, `words`, `title_1/2/3`

**注意：** knowledge_bases 必须指定，否则返回空结果。向量检索（search_type=2）需要知识库已配置嵌入模型。

## 文件预览（获取解析后的 Markdown 内容）

```
GET {platform_url}/api/mx/api/v1/file/_preview?token={token}&resource_id={file_id}&image_name={image_name}&nonce={nonce}&sign={sign}
```

签名生成规则：
1. 将 `token`、`resource_id`、`image_name`、`nonce` 四个参数按**参数名 ASCII 排序**
2. 拼接为 `key1=val1&key2=val2` 格式
3. 计算 MD5 得到 `sign`

请求参数：

| 字段 | 类型 | 说明 |
|------|------|------|
| token | string | 认证 token |
| resource_id | string | 文件 ID |
| image_name | string | 图片 ID（获取文件内容时留空，获取嵌入图片时传图片 ID） |
| nonce | string | 随机数（如 `str(random.random())`） |
| sign | string | MD5 签名 |

返回：文件解析后的 Markdown 二进制数据流（或图片二进制数据）。

## 列举所有可访问的智能体

获取当前用户有访问权限的所有智能体（自己创建 + 共享 + 公开）。用于确定对话目标。

```
GET {platform_url}/api/app/at/api/v1/assistants?page={page}&perpage={perpage}&assistant_type={t1}&assistant_type={t2}
Header: Access-Token: {token}
```

请求参数（query string）：

| 字段 | 类型 | 说明 |
|------|------|------|
| page | int | 页码（默认 1） |
| perpage | int | 每页条数（默认 10，建议 50）。**注意是 `perpage` 不是 `pageSize`，传 `pageSize` 不生效** |
| assistant_type | int[] | **可选**，智能体类型筛选，**多值用重复参数传递**（不是逗号、不是 `[]=`）。空=所有。可选值见下 |

`assistant_type` 取值：

| 值 | 含义 | API 可直接对话？ |
|----|------|-----------------|
| `0` | 聊天助手 | ✅ |
| `1` | 交互生成类助手 | ✅ |
| `2` | 嵌入第三方应用 | ❌ 需第三方应用实现，API 不可直接对话 |
| `3` | 工作流 | ✅ |
| `4` | 多智能体（通过问题分类器路由给子智能体的编排型） | ✅ |

**多值参数示例**：`?assistant_type=0&assistant_type=3`（聊天助手 + 工作流）

**已验证不支持**的写法：
- `?assistant_type=0,3`（逗号分隔）→ 400 错误
- `?assistant_type[]=0`（数组括号）→ 400 错误

返回关键字段（顶层）：

- `code`: 200 表示成功
- `result`: 智能体数组
- `total`: 当前用户可见总数
- `assistant_score_switch`: 评分开关（与列表展示无关）

返回关键字段（`result[]` 每项）：

| 字段 | 说明 |
|------|------|
| `assistant_id` | 智能体 ID（**对话接口要用**） |
| `assistant_name` | 名称 |
| `description` | 描述 |
| `assistant_type` | 智能体类型（0/1/2/3/4，见上表） |
| `published` | 是否已发布 |
| `public` | 是否公开 |
| `is_stick` / `fix_top` | 是否置顶 |
| `questions_num` | 累计提问数 |
| `creator_id` / `creator_nickname` | 创建者 |
| `tags_info` | 标签数组（每项含 `name`） |
| `knowledge_bases` | 关联的知识库 |
| `llm_model_info` | 使用的 LLM 模型 |
| `workflow_info` | 关联的工作流 |
| `created_at` / `updated_at` | 时间戳 |

**注意：**
- `total` 是平台统计总数，实际返回的可见数可能略少（部分智能体已发布但无权限）
- 若只看自己创建的，可改用 `GET /api/app/at/api/v1/assistants/my`（参数不同，本 skill 未封装）

## 获取当前用户信息

用于拿 `user_id`，作为创建会话接口的 path 参数。

```
GET {platform_url}/api/as/user/getUserInfo
Header: Access-Token: {token}
```

返回 `result.id` 即为 `user_id`（如 `"admin"`）。

## 创建智能体会话

智能体对话前必须先创建会话，拿到 `session_id`。

```
POST {platform_url}/api/app/at/api/v1/assistant/session/{user_id}
Header: Access-Token: {token}
Content-Type: application/json
```

请求体（body）：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| assistant_id | string | ✅ | 智能体 ID |
| name | string | ❌ | 会话标题 |
| knowledge_base_id | string | ❌ | 限定知识库 ID |
| file_id | string | ❌ | 限定文件 ID |

返回 `result.session_id`。注意：服务端不回显 assistant_id / knowledge_base_id 等入参，只返回 session_id 和 name。

## 与智能体对话（WebSocket）

通过 WebSocket 进行流式对话，支持类型 0/1/3 的智能体。

```
WS {ws_scheme}://{host:port}/api/app/at/api/v1/assistant/{session_id}/chat?access-token={token}
```

- `ws_scheme`: `wss`（HTTPS 平台）或 `ws`（HTTP 平台）
- `host:port`: 同 platform_url
- `session_id`: 从创建会话接口拿到
- `access-token`: 通过 query string 传递（不是 header）

⚠️ **路径前缀**：是 `/api/app/at/api/v1/`，与文档中简写的 `/api/v1/` 不同。

⚠️ **query 字段名**：是 `access-token`（连字符），不是 `access_token` 或 `token`。

请求消息体（JSON，发送到 WS）：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| question | string | ✅ | 用户问题 |
| history | array | ❌ | 问答历史（多轮对话用，第一次为空 `[]`） |
| knowledge_bases | array[string] | ❌ | 知识库 ID 列表（与 `knowledge_base_only=true` 配合） |
| knowledge_base_only | bool | ❌ | 仅从知识库找答案，默认 false（false 时模型知识兜底） |
| flag | int {0,1} | ✅ | 默认 0；为 1 时客户端主动断开（中断响应吐字） |
| prompt_id | int | ❌ | 指令 ID |
| related_session_ids | array[string] | ❌ | 相关会话 ID（多智能体路由到子智能体时用） |

**响应帧协议（重要）**：

服务端连续推送多条 JSON 帧，**每帧 answer 是完整答案的累积**（不是增量）。
新帧的 answer 总是包含旧帧的全部内容 + 新增片段。最终答案 = 最后一帧的 answer。

每帧字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| answer | string | **累积式**完整答案（取最后一帧） |
| steps | array | 后台执行步骤 |
| history | array | 问答历史（最后一帧才有完整内容） |
| source | array | 知识库引用来源 |
| status | int | 1=进行中，2=完成 |
| message_id | string | 消息 ID |
| questions | array | 推荐后续问题 |
| model_amount | null/int | token 消耗 |
| next_assistant_id | string | 多智能体路由目标（type=4 用） |

`steps[]` 每项字段：

| 字段 | 说明 |
|------|------|
| id | 步骤 ID（如 `terms_process`、`question_optimize`） |
| name | 步骤中文名（如"术语查询"、"问题优化"） |
| status | `running` / `finished` |
| result | 步骤结果摘要（如"关联术语27个"） |
| error | 错误信息（如有） |

**结束信号**：服务端主动关闭 WS 连接（不是某帧的 flag=1）。客户端读到 recv 异常即结束。

### 多智能体（type=4）路由的特殊行为

当 `assistant_id` 是 type=4（多智能体）时，服务端会先做意图识别，根据子智能体类型不同行为：

| 子智能体类型 | 服务端行为 |
|---|---|
| **type=0 / type=4** | 自动中转，在**当前 WS 连接**累积返回完整答案 |
| **type=1 / type=3** | **只返回路由提示**（如"已为您匹配【X】智能体，请按提示填写相关信息…"）+ `next_assistant_id` 字段；客户端需自行接力 |

**type=1/3 手动接力流程**（脚本默认自动完成）：

1. 从响应帧的 `next_assistant_id` 字段拿到子智能体 ID
2. （可选）通过 `GET /api/app/at/api/v1/assistant/{assistant_id}` 拿子智能体详情
3. 为子智能体创建新会话（同创建会话接口）
4. 用新 `session_id` 发起新的 WS 对话，**关键：在请求 body 里传 `related_session_ids: [父会话ID]`**

## 获取智能体详情

```
GET {platform_url}/api/app/at/api/v1/assistant/{assistant_id}
Header: Access-Token: {token}
```

返回字段与列举接口一致，但**多了 `workflow_info` 详情**（type=3 工作流智能体的 `dify_web_url` 等字段只有这里能拿到）。

| 关键字段 | 说明 |
|---|---|
| `assistant_id` / `assistant_name` / `description` | 基础信息 |
| `assistant_type` | 类型（0/1/2/3/4） |
| `workflow_id` | 关联的工作流 ID（type=3 才有，整数如 `4`） |
| `llm_model_id` | 默认使用的 LLM 模型 ID（执行工作流时 body 里要带上） |
| `workflow_info` | 工作流详情对象，含 `id` / `.name` / `.type` / `.dify_web_url` / `.dify_address` / `.api_key` |
| `llm_model_info` | 使用的 LLM 模型 |
| `knowledge_bases` | 关联知识库 |
| 其他字段 | 同列举接口 |

## 获取工作流表单配置

仅对 type=3 工作流智能体有效。返回该工作流的表单字段定义，用于在执行前渲染表单 UI 或校验用户输入。

```
GET {platform_url}/api/app/at/api/v1/assistant/workflow/config/{workflow_id}
Header: Access-Token: {token}
```

- `workflow_id` 来自 `GET /api/app/at/api/v1/assistant/{assistant_id}` 详情接口的 `workflow_id` 字段
- 是**整数**（如 `4`），不是字符串

返回 `result` 字段：

| 字段 | 说明 |
|------|------|
| `opening_statement` | 开场白 |
| `suggested_questions` | 推荐问题 |
| `suggested_questions_after_answer` | 回答后推荐开关 |
| `more_like_this` | 更多类似开关 |
| `user_input_form` | **表单字段数组**，见下 |

`user_input_form[]` 每项是 `{<field_type>: <field_def>}` 形式，例如：

```json
{
  "text_input": {
    "variable": "file_name",
    "label": "教材名称",
    "type": "text-input",
    "max_length": 256,
    "required": true,
    "options": []
  }
}
```

字段类型对照：

| dict key | `type` 字段 | 说明 |
|---|---|---|
| `text_input` | `text-input` | 单行文本 |
| `paragraph` | `paragraph` | 多行文本 |
| `select` | `select` | 下拉选择，options 数组里是可选值 |
| `file_list` | `file-list` | 文件列表，含 `allowed_file_types`、`allowed_file_extensions`、`allowed_file_upload_methods` |

`field_def` 关键字段：

| 字段 | 说明 |
|------|------|
| `variable` | 变量名（执行时 input[] 里的 key） |
| `label` | 标签（中文显示名） |
| `type` | 字段类型（连字符形式） |
| `required` | 是否必填 |
| `max_length` | 最大长度 |
| `options` | select 类型的可选值 |
| `allowed_file_types` | file-list 允许的文件大类（如 `["document"]`） |
| `allowed_file_extensions` | file-list 允许的扩展名 |

⚠️ **关于内部字段**：部分工作流（如 `datrix_*` 系列）会声明 `datrix_sysconfig_url` / `datrix_token` / `datrix_assistant_setting` 等 required 字段，但服务端实际不严格校验（前端会自动注入）。这些字段识别规则：`variable == label` 且全 ASCII，或以 `datrix_` / `sys_` / `internal_` 开头。

## 执行工作流（WebSocket，工作流模式）

通过 WebSocket 真正执行 Dify 工作流，与聊天保底模式（`/chat`）不同。

```
WS {ws_scheme}://{host:port}/api/app/at/api/v1/assistant/workflow/{session_id}/run?access-token={token}&user_id={user_id}
```

- 比聊天模式多了 `/workflow/` 段和 `user_id` query
- 路径前缀仍是 `/api/app/at`
- query 字段名仍是 `access-token`（连字符）

请求消息体（JSON）：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `session_id` | string | ✅ | 会话 ID |
| `question` | string | ✅ | 问题文本（一般从表单值拼接） |
| `input` | array | ✅ | 表单值数组，见下 |
| `llm_model_id` | string | ✅ | 模型 ID，从详情接口拿 |
| `workflow_id` | int | ❌ | 实测传 `0` 也可，会从 session 关联 |
| `history` | array | ❌ | 工作流模式通常传 `[]` |
| `knowledge_bases` | array | ❌ | 关联知识库 |
| `knowledge_base_only` | bool | ❌ | 默认 false |
| `knowledge_base_files` | array | ❌ | 默认 `[]` |
| `file_ids` | array | ❌ | 默认 `[]` |
| `logfilesList` | array | ❌ | 默认 `[]` |
| `file_qa_active` | bool | ❌ | 默认 false |
| `flag` | int | ❌ | 默认 0 |
| `prompt_id` | int | ❌ | 默认 0 |
| `related_session_ids` | array | ❌ | 多智能体路由时传父会话 ID |

`input[]` 数组每项：

```json
{
  "type": "text-input" / "select" / "file-list" / "paragraph",
  "key": "<variable>",
  "key_name": "<label>",
  "value": "<string or array>"
}
```

### 响应帧（**工作流模式与聊天模式协议完全不同！**）

| 字段 | 工作流模式 | 聊天模式 |
|------|-----------|---------|
| `answer` | ❌ **增量式 token 流**（每帧 JSON 编码的单 token，需拼接） | ✅ 累积式（取最后一帧） |
| `status` | 1=进行中 / 2=完成 / **3=错误** | 1=进行中 / 2=完成 |
| `steps[]` | 通常为空 | 含术语查询、问题优化等 |
| `history[]` | 通常为空 | 最后一帧有完整内容 |
| `source[]` | 可能有 | 可能有 |
| `frames_count` | **远多于聊天**（实测 1400~2100 帧 vs 聊天几百帧） | 较少 |

### answer 协议（工作流模式重点）

工作流模式的 `answer` 是**增量式 token 流**，跟聊天模式相反：

```
帧 1 ~ N-2:  {"answer": "<JSON 编码的单个 token>", "status": 1, ...}
              每 answer 是 JSON 字符串，需 json.loads 解码
              例如 "\"#\""、 "\"《\""、 "\"测试\""

帧 N-1:      {"answer": "<token 流的合并快照>", "status": 1, ...}
              长度较大，是已发送 token 的拼接，已包含在累积里，跳过避免重复

帧 N:        {"answer": "", "status": 2, ...}    ← 结束信号
```

**完整答案 = 把所有 status=1 帧的 answer 解码后拼接**

最终 answer 通常是含 ` ```echarts ` 代码块的 Markdown 文本，结构形如：

```markdown
# 《XXX》报告
...Markdown 报告内容（含表格、详细评语等）...

```echarts
{ ... ECharts 配置 JSON ... }
```
```

### 错误处理（status=3）

服务端校验失败或工作流执行异常时，返回**单帧**响应：

```json
{
  "answer": "API request failed with status 400 BAD REQUEST: {\"code\":\"invalid_param\",\"message\":\"...\",\"status\":400}\n",
  "status": 3,
  "answer_at": "0001-01-01 00:00:00",
  "create_at": "2026-07-20 11:27:05",
  "message_id": "...",
  "steps": [],
  "source": []
}
```

`status=3` 时 `answer` 字段是错误信息（内含原始 JSON），客户端应解析出 `message` 字段提示用户。
