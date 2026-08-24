# AutoXiaoyuAI 使用场景指南

模型在调用本 skill 时，根据用户意图选择对应的流程。**不需要读完所有场景**，匹配到就走。

---

## 场景决策树

```
用户提到知识库相关操作
  ├─ 要搜文件？ → 场景 A（关键词查询）或 场景 B（语义查找内容）
  ├─ 要浏览/列举文件？ → 场景 C
  ├─ 要下载原始文件？ → 场景 D
  ├─ 要直接看文件内容 / 获取解析好的 Markdown？ → 场景 F（预览）
  └─ 复杂任务（评分、分析、对比等）→ 场景 E（链路串联）
```

**场景 D vs 场景 F 选择建议：**
- 需要原始文件（本地编辑、转存）→ 场景 D（下载）
- 只看内容 / 内容分析 / 评分 / 本地解析效果差 → 场景 F（预览，一步到位拿 Markdown 全文 + 图片）

---

## 场景 A：根据关键词查询文件

> 用户说："知识库里有没有发票"、"搜一下 PDF 文件"、"找一下叫 xxx 的文件"

```bash
# 只需一行
python scripts/search_files.py --keyword "关键词"
```

用户有进一步要求时再加参数：限定文档类型 `--file-type 2`、精准匹配 `--precise`、限定知识库 `--kb-id`。

---

## 场景 B：基于语义查找文件内容片段

> 用户说："知识库里有没有关于 xx 的内容"、"帮我找找 xx 相关的段落"

**⚠️ 不要直接搜全库，先确定目标知识库：**

```bash
# 1. 先列举知识库
python scripts/search_knowledge_bases.py

# 2. 根据库名/描述筛选相关的，告诉用户并确认
#    "我找到以下可能相关的知识库：xxx、xxx，优先搜索这些可以吗？"

# 3. 用户确认后再搜索
python scripts/search_content.py --query "查询内容" --kb-id <筛选出的知识库ID>
```

参数调整：结果太少 → 降低 `--score-threshold` 或加大 `--top-n`；不够准 → 提高阈值或加 `--kb-id` 缩小范围。

---

## 场景 C：浏览/列举文件

> 用户说："看看这个知识库里有什么文件"、"列举 xxx 知识库的文件"

```bash
# 先拿到知识库 ID（如果还没有）
python scripts/search_knowledge_bases.py --keyword "关键词"

# 列举顶层
python scripts/list_files.py --parent-id <知识库ID>

# 钻取子文件夹
python scripts/list_files.py --parent-id <文件夹ID>
```

---

## 场景 D：下载文件

> 用户说："把这个文件下载下来"、"给我下载链接"

```bash
python scripts/generate_download_url.py --file-id <文件ID>

# 拿到 signatureUrl 后，用 curl 下载
curl -o "文件名.pdf" "<signatureUrl>"
```

**链接有效期 3 小时**，过期需重新生成。

---

## 场景 F：文件预览（获取 Markdown 内容）⭐

> 用户说："帮我看看这个文件的内容"、"直接把文件内容给我"、"读取这个 PDF 的文字"、"不需要下载，看看写了什么"

**适合场景：**
- 只想看内容，不想下载原始文件
- 本地解析效果不佳（图片型 PDF、复杂排版、音视频等）
- 需要快速获取文件全文用于 LLM 分析/评分/汇总

```bash
# 生成预览并保存为 Markdown（自动下载嵌入图片）
python scripts/generate_preview.py --file-id <文件ID> --file-name "文件名.pdf" --save

# 批量预览多个文件
python scripts/generate_preview.py --file-info '[["file_id1.pdf","名称1.pdf"],["file_id2.docx","名称2.docx"]]' --save

# 只生成预览链接，不保存
python scripts/generate_preview.py --file-id <文件ID> --file-name "文件名.pdf"
```

**输出结构：**

```text
preview_output/
├── 文件名.md          # 解析后的 Markdown 全文（图片路径已改写为 images/xxx）
└── images/
    └── xxx.jpg        # Markdown 中引用的所有图片
```

**步骤 7 vs 步骤 6 选择：**

| | 步骤 6（下载） | 步骤 7（预览） |
|---|---|---|
| 返回内容 | 原始文件（需额外解析） | 解析后的 Markdown + 图片 |
| 操作步骤 | 下载链接 → curl → 解析 skill | 一条命令直接拿到 |
| 适合 | 需要原始文件、本地二次处理 | 看内容 / 分析 / 评分 |

---

## 场景 E：复杂任务链路串联

> 用户说："根据评分标准对知识库的作品打分"、"分析知识库里的文件并汇总"

这类任务需要多个 skill 协作，AutoXiaoyuAI 负责其中"从知识库取文件"的环节。

### 典型链路（下载原始文件）

```
1. GetXiaoyuAIToken     → 确认 token 有效（如果过期则重新获取）
2. AutoXiaoyuAI 搜知识库 → search_knowledge_bases.py → 拿到 knowledge_base_id
3. AutoXiaoyuAI 列举文件 → list_files.py → 拿到 file_id 列表
4. AutoXiaoyuAI 下载链接 → generate_download_url.py → 拿到 signatureUrl
5. curl 下载到本地     → 拿到本地文件路径
6. 其他 skill 读取内容 → pdf / docx / pptx skill → 提取文本
7. LLM 处理           → 根据业务逻辑分析、评分、汇总等
```

### 典型链路（预览获取 Markdown 内容）⭐ 推荐

比下载链路更简洁，**一步拿到解析好的 Markdown 全文和所有嵌入图片**，跳过下载 + 本地解析两个环节：

```
1. GetXiaoyuAIToken           → 确认 token 有效
2. AutoXiaoyuAI 搜知识库       → search_knowledge_bases.py → 拿到 knowledge_base_id
3. AutoXiaoyuAI 列举/搜索文件  → list_files.py / search_files.py → 拿到 file_id 列表
4. AutoXiaoyuAI 文件预览       → generate_preview.py --save → 直接获得 .md 文件 + images/ 目录
5. 读取 .md 文件内容         → 直接 read_file 即可，无需其他 skill 解析
6. LLM 处理                → 根据业务逻辑分析、评分、汇总等
```

**优势：** 跳过下载原始文件 + pdf/docx/pptx skill 解析两个环节，平台端解析对图片型 PDF、复杂排版文档效果更好。

### 也可以用语义搜索替代步骤 2-3

如果任务是基于内容查找而非浏览所有文件，可用 `search_content.py` 直接定位相关内容片段，跳过逐个列举：

```
1. GetXiaoyuAIToken          → 确认 token
2. AutoXiaoyuAI 搜知识库      → search_knowledge_bases.py → 筛选目标库
3. AutoXiaoyuAI 语义查找内容  → search_content.py --query "..." --kb-id <ID>
4. 根据返回的 file_id      → 生成下载链接 → 下载 → 读取 → 处理
```

也可以用步骤 7 预览直接拿到 Markdown 内容：

```
1. GetXiaoyuAIToken          → 确认 token
2. AutoXiaoyuAI 搜知识库      → search_knowledge_bases.py → 筛选目标库
3. AutoXiaoyuAI 语义查找内容  → search_content.py --query "..." --kb-id <ID>
4. AutoXiaoyuAI 文件预览      → generate_preview.py --file-id <ID> --save → .md + images/
5. 读取 .md 内容 → LLM 处理
```

### 关键提醒

- **token 是前置条件**：任何操作前先确认配置文件有有效的 token
- **ID 要传递好**：knowledge_base_id → list_files → file_id → generate_download_url → signatureUrl，每步的输出是下步的输入
- **3 小时链接时效**：下载链接生成后尽快使用
- **文件大时注意**：大文件（视频等）下载耗时长，设合理 timeout
