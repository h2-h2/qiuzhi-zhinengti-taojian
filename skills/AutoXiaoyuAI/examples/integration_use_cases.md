# AutoXiaoyuAI 联动场景：知识库/文件搜索 + 智能体/工作流

本指南演示**前序步骤（搜索知识库、搜文件、列举文件、预览图片）与智能体/工作流步骤的联动**。

核心思想：**智能体接口需要的 `file_id` / `knowledge_base_id` 不要凭猜测，必须先用前面的步骤搜出来再传**；**智能体返回的 Markdown 文本里的 `![](xxx.jpg)` 图片，可以用预览接口拉真实图片**。

---

## 场景 G：智能体需要 file_id 时 — 先搜文件再传

> 用户说："让采购助手分析一下『采购管理办法.pdf』"、"把这个文件交给智能体审阅"

`chat_assistant.py` 的 `--file-id` 参数、`run_workflow.py` 表单里的 `input_file` 字段都需要真实的 file_id，**必须从前面步骤拿**。

### 链路

```
1. 步骤1   → 确认配置（token、platform_url）
2. 步骤2   → 搜知识库，拿到 knowledge_base_id
3. 步骤3/4 → 关键词查询 或 语义搜索，拿到 file_id
4. 步骤9   → 把 file_id 传给 --file-id 参数
```

### 实操

```bash
# 1) 确认配置
cat skills/GetXiaoyuAIToken/assets/config.json    # 或先跑 GetXiaoyuAIToken

# 2) 搜知识库（按关键词筛选相关的库）
python skills/AutoXiaoyuAI/scripts/search_knowledge_bases.py --keyword "采购"
# → 假设拿到 knowledge_base_id = "kb_abc123"

# 3a) 方案一：关键词查文件（知道文件名一部分）
python skills/AutoXiaoyuAI/scripts/search_files.py \
    --keyword "采购管理办法" \
    --kb-id "kb_abc123" \
    --precise
# → 假设拿到 file_id = "2026041611_xxx.pdf"

# 3b) 方案二：语义查找（不知道文件名，按内容找）
python skills/AutoXiaoyuAI/scripts/search_content.py \
    --query "采购流程的审批环节" \
    --kb-id "kb_abc123"
# → 返回内容片段 + 关联的 file_id

# 4) 把 file_id 传给智能体（type=0/1/4 聊天模式）
python skills/AutoXiaoyuAI/scripts/chat_assistant.py \
    --assistant-id <采购助手ID> \
    --question "请分析这个文件的核心要点" \
    --file-id "2026041611_xxx.pdf" \
    --knowledge-base-id "kb_abc123" \
    --knowledge-base-only
```

---

## 场景 H：智能体需要 knowledge_base_id 时 — 限定答案来源

> 用户说："让助手只从我指定的知识库回答"、"不要让模型自由发挥，只用 XX 库的内容"

`chat_assistant.py` 的 `--knowledge-base-id` / `--knowledge-bases` + `--knowledge-base-only` 三件套可以实现。

### 链路

```
1. 步骤1 → 确认配置
2. 步骤2 → 拿 knowledge_base_id
3. 步骤9 → 传 --knowledge-base-id + --knowledge-base-only
```

### 实操

```bash
# 1) 搜知识库
python skills/AutoXiaoyuAI/scripts/search_knowledge_bases.py --keyword "制度"
# → 拿到 knowledge_base_id = "kb_xxx"

# 2) 限定单知识库回答
python skills/AutoXiaoyuAI/scripts/chat_assistant.py \
    --assistant-id <智能体ID> \
    --question "10万元以下的采购流程？" \
    --knowledge-base-id "kb_xxx" \
    --knowledge-base-only

# 或者限定多知识库
python skills/AutoXiaoyuAI/scripts/chat_assistant.py \
    --assistant-id <智能体ID> \
    --question "对比两套制度的差异" \
    --knowledge-bases "kb_xxx" "kb_yyy" \
    --knowledge-base-only
```

> `--knowledge-base-only=true` 时，模型只能从指定知识库找答案；不传时模型知识兜底（如果知识库里没有相关内容，会用模型自己的知识回答）。

---

## 场景 I：智能体回复含图片 — 用预览接口拉图

> 用户说："智能体给我返回了一段带图的内容，图片怎么看？"

小禹AI智能体的回答（answer）本身是 Markdown 文本，里面可能含有图片引用，形如：

```markdown
根据知识库的内容，相关流程图如下：

![流程图](2026041611_abc_xyz_lv0/aaa.jpg)

主要分为以下几个阶段：...
```

这种 `![alt](file_id/image_id)` 格式的图片，**直接显示是看不到的**，需要用步骤 7 的预览接口拉取。

### 链路

```
1. 步骤9 → 智能体回复（含 ![](file_id/image_id) 图片引用）
2. 解析 → 从 answer 里正则提取所有图片引用
3. 步骤7 → 用 --file-id 传 file_id 部分、--image-name 传 image_id 部分，保存图片
4. 展示 → 图片保存到本地后用图片查看器/Markdown 渲染器展示
```

### 实操

```bash
# 1) 先拿到智能体回答（用 JSON 模式方便解析）
python skills/AutoXiaoyuAI/scripts/chat_assistant.py \
    --assistant-id <智能体ID> \
    --question "采购流程的流程图" \
    --json > answer.json

# answer 字段是 Markdown 文本，里面可能有：
#   ![流程图](2026041611_abc/aaa.jpg)
#   ![架构图](2026041611_def/bbb.png)
#
# 解析规则：图片 URL 是 "file_id/image_id" 格式
#   - file_id = URL 中 "/" 之前的部分（如 2026041611_abc）
#   - image_id = URL 中 "/" 之后的部分（如 aaa.jpg）

# 2) 对每张图片，用预览接口拉取（注意 --file-id 和 --image-name 分别传）
python skills/AutoXiaoyuAI/scripts/generate_preview.py \
    --file-id "2026041611_abc" \
    --file-name "流程图" \
    --image-name "aaa.jpg" \
    --save
# → 保存到 ./preview_output/流程图.jpg
```

### 用 Python 脚本自动批量提取图片

如果回答里图片很多，可以写个小脚本批量提取并下载：

```python
import json
import re
import subprocess

# 读 answer
with open("answer.json", "r", encoding="utf-8") as f:
    data = json.load(f)
answer = data["answer"]

# 正则提取所有 ![alt](file_id/image_id) 形式的图片引用
pattern = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
images = pattern.findall(answer)
print(f"找到 {len(images)} 张图片")

for alt, url in images:
    if "/" not in url:
        continue
    file_id, image_id = url.split("/", 1)
    print(f"下载: {alt} ({file_id}/{image_id})")
    subprocess.run([
        "python", "skills/AutoXiaoyuAI/scripts/generate_preview.py",
        "--file-id", file_id,
        "--file-name", alt or image_id,
        "--image-name", image_id,
        "--save",
    ])
```

### 工作流模式（step10）的图片处理

工作流模式（`run_workflow.py`）的 answer 通常更长（含完整报告 + ECharts 代码块），如果里面有图片引用：

```bash
# 用 --split-sections 拿到 sections.text（去掉 echarts 代码块的纯文本）
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <工作流ID> --field k=v ... \
    --json --split-sections > wf.json

# sections.text 里如果有 ![](file_id/image_id)，处理方式跟上面一样
```

> ⚠️ 注意：ECharts 代码块（` ```echarts { ... } ``` `）不是图片，是前端图表配置，需要用 ECharts 渲染库展示（HTML/前端框架），不是预览接口能拉的。

---

## 场景 J：工作流模式的 input_file 字段 — 先列举文件再填表单

> 用户说："让教材审阅助手审阅这份教材"、"对知识库里的某份 PDF 跑工作流"

工作流智能体（type=3）通常有 `input_file` 这种 file-list 字段，**必须传真实的 file_id 数组**，不能瞎填。

### 链路

```
1. 步骤1   → 确认配置
2. 步骤2   → 搜知识库，拿 knowledge_base_id
3. 步骤5   → 列举文件，拿 file_id（或多文件 ID 列表）
4. 步骤10  → 填 input_file 字段执行工作流
```

### 实操

```bash
# 1) 搜知识库
python skills/AutoXiaoyuAI/scripts/search_knowledge_bases.py --keyword "教材"
# → knowledge_base_id = "kb_textbook"

# 2) 列举该知识库的文件
python skills/AutoXiaoyuAI/scripts/list_files.py --parent-id "kb_textbook"
# → 拿到一批 file_id，例如：
#   2026041611_textbook_ch1.pdf
#   2026041611_textbook_ch2.pdf
#   2026041611_textbook_ch3.pdf

# 3) 看看工作流需要哪些字段
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <教材审阅助手ID> \
    --show-form
# 假设表单字段：
#   file_name (text-input, 必填)
#   file_type (select, 必填，5 个枚举值)
#   input_file (file-list, 必填，可传多个)

# 4) 单文件审阅
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <教材审阅助手ID> \
    --field file_name="数据采集教材" \
    --field "file_type=活页式/工作手册式教材（如项目化、任务驱动型）" \
    --field input_file=2026041611_textbook_ch1.pdf

# 5) 多文件审阅（file-list 支持逗号分隔）
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <教材审阅助手ID> \
    --field file_name="数据采集教材" \
    --field "file_type=活页式/工作手册式教材（如项目化、任务驱动型）" \
    --field input_file=2026041611_textbook_ch1.pdf,2026041611_textbook_ch2.pdf,2026041611_textbook_ch3.pdf

# 或者用 --fields-json 更清晰（适合多文件场景）
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <教材审阅助手ID> \
    --fields-json '{
        "file_name": "数据采集教材",
        "file_type": "活页式/工作手册式教材（如项目化、任务驱动型）",
        "input_file": [
            "2026041611_textbook_ch1.pdf",
            "2026041611_textbook_ch2.pdf",
            "2026041611_textbook_ch3.pdf"
        ]
    }' \
    --json --split-sections
# → 输出含 sections.text（Markdown 报告）和 sections.echarts[]（ECharts 评分图配置）
```

---

## 场景 K：完整审阅链路 — 从搜文件到拿评分图

> 用户说："帮我把知识库里这份 PDF 丢给教材审阅助手，拿到完整的评分报告"

这是场景 J 的完整版，含所有前置步骤和后置结果处理。

### 完整链路

```
1. 步骤1   确认配置
2. 步骤2   搜知识库
3. 步骤3/5 关键词查/列举文件，拿到 file_id
4. 步骤8   列举智能体，找到 type=3 工作流（教材审阅助手）
5. 步骤10  填表单执行工作流
6. 后处理  ECharts 配置 → 渲染图表；Markdown 报告 → 展示给用户
```

### 实操（按顺序执行）

```bash
# 1) 确认 token 有效
cat skills/GetXiaoyuAIToken/assets/config.json

# 2) 搜知识库
python skills/AutoXiaoyuAI/scripts/search_knowledge_bases.py --keyword "教材"
# → kb_id

# 3) 列举文件
python skills/AutoXiaoyuAI/scripts/list_files.py --parent-id <kb_id>
# → file_id

# 4) 列举智能体，找 type=3
python skills/AutoXiaoyuAI/scripts/list_assistants.py --type 3
# → assistant_id（如 llmai_body_2044271197622104064）

# 5) 看表单字段定义
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <assistant_id> --show-form

# 6) 执行工作流
python skills/AutoXiaoyuAI/scripts/run_workflow.py \
    --assistant-id <assistant_id> \
    --field file_name=测试教材 \
    --field "file_type=活页式/工作手册式教材（如项目化、任务驱动型）" \
    --field input_file=<file_id> \
    --json --split-sections > result.json

# 7) 从 result.json 提取：
#    - sections.text → Markdown 报告，直接展示
#    - sections.echarts[0] → ECharts 配置 JSON，可保存为 .json 后用 ECharts 渲染
python -c "
import json
d = json.load(open('result.json', encoding='utf-8'))
print('=== 报告 ===')
print(d['sections']['text'][:500] + '...')
print(f\"\\n=== ECharts 配置（{len(d['sections']['echarts'])} 个）===\")
for i, e in enumerate(d['sections']['echarts']):
    with open(f'chart_{i+1}.json', 'w', encoding='utf-8') as f:
        json.dump(json.loads(e), f, ensure_ascii=False, indent=2)
    print(f'chart_{i+1}.json 已保存，可用 ECharts 渲染')
"
```

---

## 速查表：何时用哪个步骤

| 用户意图 | 用哪个前序步骤 | 配合哪个智能体步骤 |
|---------|--------------|------------------|
| "让助手只从 XX 库回答" | step2 搜知识库 | step9 `--knowledge-base-id` |
| "让助手分析这个文件" | step3 关键词查 / step4 语义查 / step5 列举 | step9 `--file-id` |
| "审阅知识库里的这份 PDF"（type=3） | step5 列举 | step10 `--field input_file=<file_id>` |
| "智能体返回了图片怎么看" | — | step7 预览图片（`--file-id` + `--image-name`） |
| "审阅多份教材"（type=3） | step5 列举多个 | step10 `--field input_file=a,b,c` 或 `--fields-json` |

## 关键提醒

1. **所有 ID 都要先搜再传**：`file_id` / `knowledge_base_id` / `assistant_id` 都不可凭猜测，先用对应步骤拿出来
2. **图片引用解析规则**：`![](file_id/image_id)` 中 `/` 之前是 file_id，之后是 image_id；预览接口 `--file-id` 传前者、`--image-name` 传后者
3. **ECharts 不是图片**：` ```echarts ` 代码块是前端图表配置 JSON，要用 ECharts 渲染库（前端展示），不能当图片拉
4. **type=3 必须用 step10**：聊天模式（step9）对 type=3 只是保底，拿不到 ECharts/报告等完整输出
5. **token 是前置**：所有步骤前先确认 `skills/GetXiaoyuAIToken/assets/config.json` 里有有效 token
