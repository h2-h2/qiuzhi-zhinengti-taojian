# PDF-Word 互转（简历写手内置能力）

> 说明：本能力由简历写手自行实现（内置 `scripts/pdf_word.py`），并非来自「项目经历修改专家」——该专家的方法论聚焦项目经历写作，不含 PDF/Word 转换。以下为简历写手落地的真实互转方案。

## 一、为什么需要互转

- **PDF → DOCX**：用户常有一份现成 PDF 简历想改成 Word 再精修（导入旧简历）。
- **DOCX → PDF**：简历写手生成 DOCX 后，投递/上传通常要 PDF 版（导出投递格式）。

两方向都不需要小禹AI token，是纯本地能力。

## 二、工具与用法

`scripts/pdf_word.py`（依赖 `pip install pdfplumber python-docx pywin32`）：

```bash
# PDF -> DOCX：把用户给的 PDF 简历转成可编辑草稿
python scripts/pdf_word.py pdf2docx 用户简历.pdf 草稿.docx

# DOCX -> PDF：生成 docx 后导出 PDF 投递（Windows 用 Word COM，最准）
python scripts/pdf_word.py docx2pdf 简历.docx 简历.pdf
```

## 三、实现要点

### PDF → DOCX
1. 用 `pdfplumber` 读取每页 `chars`（含坐标与字号）。
2. 按 `top` 四舍五入把字符聚成“行”，每行计算平均字号。
3. 取全文字号中位数作为“正文基准”；行字号 `≥1.4×` 基准 → `Heading 1`，`≥1.2×` → `Heading 2`，其余 → 普通段落。
4. 逐行写入 DOCX，保留标题层级与段落顺序。
5. 无文字的页面（扫描件/图片型）→ 抛错并提示改走“用户给信息 → 重新生成 DOCX”。

### DOCX → PDF
- 优先 `win32com` 调 Word COM，`SaveAs(FileFormat=17)` 导出 PDF（版式与 DOCX 一致，最准）。
- 无 Word 时自动退回 LibreOffice（`soffice --headless --convert-to pdf`）。
- 两者皆无 → 明确报错，不静默失败。

## 四、诚实边界与局限（绝不夸大）

- **双栏 / 表格 / 扫描件 PDF**：`pdfplumber` 按 y 坐标读取，双栏会交错、表格与图片不保留。这类 PDF 转出的 docx 只是“可编辑草稿”，版式需重排。
- **更优路径**：拿到双栏/表格/扫描件 PDF 简历时，优先请用户给纯文本信息，由简历写手按版式规格**重新生成 DOCX**，比强转质量高得多。
- **内容真实性不变**：无论互转还是重新生成，转出的草稿仍须过「⑨ 完成后审核」与「④-1 诚实性」——互转不改写内容，仅换格式。

## 五、与套件其他环节的关系

- DOCX→PDF 的导出 PDF，可直接用于 `岗位猎手/scripts/upload_resume.py` 上传投递附件。
- PDF→DOCX 的草稿，可喂回「④ 优化信息 / ④-1 项目经历专项优化」做精修，再走 ⑤ 生成规范 docx。
