# 步骤 7：文件预览（获取解析后的 Markdown 内容）

通过预览接口获取文件解析后的 Markdown 全文内容，无需下载原始文件。也支持获取 Markdown 中嵌入的图片。

**⚠️ resource_id 必须来自步骤 3/4/5 的搜索或列举结果**，不可凭猜测或随意取值。

## 脚本

```
scripts/generate_preview.py
```

## 适用场景

1. **只想看内容，不想下载文件** — 步骤 3/4 之后，直接获取解析好的 Markdown 全文
2. **本地解析效果不佳** — 图片转成的 PDF、复杂排版的文档、音视频等，平台端解析往往更好
3. **获取嵌入图片** — Markdown 内容中的图片引用 `![alt](file_id/image_id)` 未下载，可用本接口传入 `--image-name` 获取图片二进制数据

## 用法

### 获取文件内容（仅生成预览链接）

```bash
python scripts/generate_preview.py --file-id <文件ID> --file-name "报告.pdf"
```

### 获取并保存为 Markdown 文件

```bash
python scripts/generate_preview.py --file-id <文件ID> --file-name "报告.pdf" --save
# 保存到 ./preview_output/报告.md
```

### 指定保存目录

```bash
python scripts/generate_preview.py --file-id <文件ID> --file-name "报告.pdf" --save --output-dir ./output
```

### 批量获取

```bash
python scripts/generate_preview.py --file-info '[["file_id_1.pdf","名称1.pdf"],["file_id_2.docx","名称2.docx"]]' --save
```

### 获取 Markdown 中嵌入的图片

```bash
# Markdown 内容中有引用如 ![img](file_id/image_id)
# 用 --image-name 传入图片 ID 获取图片二进制数据
python scripts/generate_preview.py --file-id <文件ID> --file-name "任意" --image-name "图片ID" --save
```

### 输出原始 JSON

```bash
python scripts/generate_preview.py --file-id <文件ID> --file-name "报告.pdf" --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--file-id` / `-i` | 单个文件 ID | - |
| `--file-name` / `-n` | 文件名（用于命名保存文件） | 同 file-id |
| `--file-info` / `-f` | 批量文件信息 JSON：`[["file_id","名称"],...]` | - |
| `--image-name` | 嵌入图片 ID（获取 Markdown 中的图片） | 空 |
| `--save` / `-s` | 请求预览 URL 并保存内容到本地 | 关闭 |
| `--output-dir` / `-o` | 保存目录 | `./preview_output` |
| `--json` / `-j` | 输出原始 JSON | 关闭 |

## 工作原理

1. 根据 `token`、`resource_id`、`image_name`、`nonce` 按参数名 ASCII 排序拼接后计算 MD5 签名
2. 构建带签名的预览 URL
3. 请求 URL 返回文件解析后的 Markdown 二进制数据流（或图片二进制数据）

## 与步骤 6 的区别

| | 步骤 6（下载） | 步骤 7（预览） |
|---|---|---|
| 返回内容 | 原始文件 | 解析后的 Markdown 文本 |
| 用途 | 下载原始文件到本地 | 直接获取可读内容 |
| 链接有效期 | 3 小时 | 无限制（签名实时生成） |
| 适合 | 需要原始文件、本地处理 | 只看内容、内容分析/评分 |

## 获取嵌入图片的完整流程

```
1. 步骤 7 获取文件 Markdown → 保存为 .md 文件
2. 从 .md 文件中提取图片引用：![alt](file_id/image_id)
3. 对每个图片引用，用 --file-id 传文件ID、--image-name 传图片ID
4. --save 保存图片到本地
```

## resource_id 来源

| 来源步骤 | 说明 |
|----------|------|
| 步骤 3（关键词查询） | 搜索结果中的 `file_id` |
| 步骤 4（语义搜索） | 内容片段关联的 `file_id` |
| 步骤 5（列举文件） | 文件列表中的 `file_id` |
