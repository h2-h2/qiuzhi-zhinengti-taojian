# pdf_word.py：简历写手的 PDF ↔ Word(DOCX) 互转工具
# -*- coding: utf-8 -*-
"""
pdf_word.py - 简历写手的 PDF ↔ Word(DOCX) 互转工具

为什么需要：
- 用户常有一份 PDF 简历想改成 Word 再精修（pdf -> docx）
- 简历写手生成 DOCX 后常需导出 PDF 投递（docx -> pdf）

用法：
  # PDF -> DOCX（提取文字 + 按字号识别标题层级，保留段落顺序）
  python pdf_word.py pdf2docx 简历.pdf 简历.docx

  # DOCX -> PDF（Windows 用 Word COM；无 Word 时退回 LibreOffice）
  python pdf_word.py docx2pdf 简历.docx 简历.pdf

依赖：
  pip install pdfplumber python-docx pywin32
  Windows 转 PDF 需安装 Microsoft Word；否则需 LibreOffice（soffice）。

局限（诚实说明，不夸大）：
  - pdf2docx 提取的是“文字 + 粗略段落/标题层级”，不保留复杂表格/图片/精确版式；
    适合“把 PDF 简历转成可编辑草稿”，再由简历写手按方法论精修。
  - 表格型 / 扫描件 PDF 简历，建议仍走“用户给信息 → 简历写手重新生成 DOCX”的更优路径。
  - docx2pdf 是版式级转换，Word/LibreOffice 渲染结果与原 DOCX 一致。
"""
import sys
import os
import argparse
import subprocess


def _median(xs):
    if not xs:
        return 0
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def pdf2docx(pdf_path, docx_path):
    import pdfplumber
    from docx import Document

    doc = Document()
    all_sizes = []
    page_lines = []
    scanned_pages = 0
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            chars = page.chars
            if not chars:
                scanned_pages += 1
                continue
            # 按行分组（top 四舍五入）
            lines = {}
            for c in chars:
                y = round(c["top"])
                lines.setdefault(y, []).append(c)
            rows = []
            for y in sorted(lines):
                cs = sorted(lines[y], key=lambda c: c["x0"])
                text = "".join(c["text"] for c in cs).rstrip()
                if not text.strip():
                    continue
                avg = sum(c["size"] for c in cs) / len(cs)
                all_sizes.append(avg)
                rows.append((y, text, avg))
            page_lines.append(rows)

    if not all_sizes:
        raise RuntimeError(
            "PDF 未检测到可提取文字（可能为扫描件/图片型）。请改用：用户给信息 → 简历写手重新生成 DOCX。"
        )

    body = _median(all_sizes) or 10.0
    for rows in page_lines:
        for _y, text, size in rows:
            ratio = size / body if body else 1.0
            if ratio >= 1.4:
                doc.add_heading(text, level=1)
            elif ratio >= 1.2:
                doc.add_heading(text, level=2)
            else:
                doc.add_paragraph(text)

    doc.save(docx_path)
    return {"pages": len(page_lines), "scanned_pages": scanned_pages}


def docx2pdf(docx_path, pdf_path):
    abs_docx = os.path.abspath(docx_path)
    abs_pdf = os.path.abspath(pdf_path)
    # 优先 Word COM（Windows，版式最准）
    try:
        import win32com.client

        word = win32com.client.Dispatch("Word.Application")
        word.Visible = False
        d = word.Documents.Open(abs_docx)
        d.SaveAs(abs_pdf, FileFormat=17)  # 17 = wdFormatPDF
        d.Close()
        word.Quit()
        return "word_com"
    except ImportError:
        pass
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("Word COM 失败：%s\n" % e)
    # 退回 LibreOffice
    soffice = None
    for cand in ("soffice", "libreoffice"):
        try:
            subprocess.run([cand, "--version"], capture_output=True, check=True)
            soffice = cand
            break
        except Exception:  # noqa: BLE001
            continue
    if soffice:
        outdir = os.path.dirname(abs_pdf) or "."
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf",
             "--outdir", outdir, abs_docx],
            check=True,
        )
        return "libreoffice"
    raise RuntimeError("未找到 Word 或 LibreOffice，无法转 PDF（请安装其一）。")


def main():
    ap = argparse.ArgumentParser(description="简历写手 PDF↔DOCX 互转")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("pdf2docx", help="PDF -> DOCX")
    p1.add_argument("pdf")
    p1.add_argument("docx")
    p2 = sub.add_parser("docx2pdf", help="DOCX -> PDF")
    p2.add_argument("docx")
    p2.add_argument("pdf")
    args = ap.parse_args()

    if args.cmd == "pdf2docx":
        info = pdf2docx(args.pdf, args.docx)
        print("PDF->DOCX 完成：%s (页数=%s, 扫描页=%s)" % (args.docx, info["pages"], info["scanned_pages"]))
    elif args.cmd == "docx2pdf":
        engine = docx2pdf(args.docx, args.pdf)
        print("DOCX->PDF 完成：%s (引擎=%s)" % (args.pdf, engine))


if __name__ == "__main__":
    main()
