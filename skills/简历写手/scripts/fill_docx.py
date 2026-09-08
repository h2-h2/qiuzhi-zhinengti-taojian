# fill_docx.py：用小禹简历优化数据填充 DOCX 占位符模板
# -*- coding: utf-8 -*-
"""
fill_docx.py - 用小禹简历优化数据填充 DOCX 占位符模板

用法:
  python fill_docx.py --template 模板.docx --data 优化数据.json --output 简历.docx
  python fill_docx.py -t 模板.docx -d '{"姓名":"张三","电话":"138..."}' -o 简历.docx

特性:
  - 模板无关：自动扫描正文段落与表格单元格里的 {{字段}} 占位符
  - 多行内容：优化数据里含换行的字段，会拆成多个段落（保留原段落样式/项目符号）
  - 行内占位符：段落中夹杂其它文字的 {{字段}} 也支持，多行用换行符连接
  - 字段匹配：精确 → 去空格/忽略大小写 → 别名表（alias）
  - 缺失字段：留空并记录到报告，不报错中断

占位符约定见 assets/templates/placeholder_convention.md
"""

import argparse
import json
import re
import sys
import os
import io

# Windows 控制台 UTF-8 输出
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table, _Cell
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

PLACEHOLDER_RE = re.compile(r"\{\{\s*([^}]+?)\s*\}\}")

# 默认字段别名表：模板里可能出现的写法 → 标准字段
DEFAULT_ALIASES = {
    "name": "姓名", "phone": "电话", "mobile": "电话", "tel": "电话",
    "email": "邮箱", "mail": "邮箱", "e-mail": "邮箱",
    "objective": "求职意向", "target": "求职意向", "job": "求职意向",
    "location": "所在地", "city": "所在地", "address": "所在地",
    "education": "教育背景", "edu": "教育背景",
    "experience": "工作经历", "work": "工作经历", "workexp": "工作经历",
    "project": "项目经历", "projects": "项目经历",
    "skills": "技能特长", "skill": "技能特长",
    "self": "自我评价", "summary": "自我评价", "about": "自我评价",
    "award": "荣誉奖项", "honor": "荣誉奖项", "awards": "荣誉奖项",
    "other": "其他", "extra": "其他",
}


def normalize(key):
    return key.strip().lower()


def build_lookup(data):
    """构造 (精确, 归一化, 别名) 三套查找表，全部指向原始 value"""
    exact = {}
    norm = {}
    for k, v in data.items():
        exact[k.strip()] = v
        norm[normalize(k)] = v
    return exact, norm


def get_value(token, exact, norm):
    """按 精确 → 归一化 → 别名 顺序解析占位符的值"""
    if token in exact:
        return exact[token]
    if token in norm:
        return norm[token]
    # 别名：模板里可能写英文/别名，数据里用标准字段
    alias_std = DEFAULT_ALIASES.get(normalize(token))
    if alias_std is not None and alias_std in exact:
        return exact[alias_std]
    # 反过来：模板写标准中文，数据用英文字段
    std_alias = {v: k for k, v in DEFAULT_ALIASES.items()}
    en = std_alias.get(token)
    if en is not None and en in norm:
        return norm[en]
    return None


def insert_paragraph_after(paragraph, text=None, style=None):
    """在 paragraph 之后插入一个新段落（兼容正文与表格单元格）"""
    new_p = OxmlElement("w:p")
    paragraph._p.addnext(new_p)
    new_para = Paragraph(new_p, paragraph._parent)
    if style is not None:
        new_para.style = style
    if text:
        new_para.add_run(text)
    return new_para


def clear_paragraph_runs(paragraph):
    """清空段落所有 run"""
    for r in list(paragraph.runs):
        r._r.getparent().remove(r._r)


def fill_paragraph(paragraph, exact, norm, missing):
    """处理单个段落，返回是否有纯占位符被展开（展开后本段已填充第一行）"""
    text = paragraph.text
    tokens = PLACEHOLDER_RE.findall(text)
    if not tokens:
        return

    # 纯占位符段落：除占位符外无其它文字
    stripped = PLACEHOLDER_RE.sub("", text).strip()
    values = []
    for tk in tokens:
        val = get_value(tk, exact, norm)
        if val is None:
            missing.add(tk)
            val = ""
        values.append(str(val))

    if stripped == "":
        # 拼接所有占位符的值（支持多占位符在同一行）
        merged_lines = []
        for v in values:
            for line in (v.split("\n") if v else [""]):
                merged_lines.append(line)
        # 第一行填进当前段落
        clear_paragraph_runs(paragraph)
        if merged_lines:
            paragraph.add_run(merged_lines[0])
            # 后续行依次插入到"上一条"之后，保持原有顺序
            prev = paragraph
            for line in merged_lines[1:]:
                prev = insert_paragraph_after(prev, line, prev.style)
        return

    # 行内占位符：替换子串，多行用换行符连接
    def repl(m):
        tk = m.group(1)
        val = get_value(tk, exact, norm)
        if val is None:
            missing.add(tk)
            return ""
        return str(val)

    new_text = PLACEHOLDER_RE.sub(repl, text)
    clear_paragraph_runs(paragraph)
    # 用 <w:br/> 保留换行
    parts = new_text.split("\n")
    paragraph.add_run(parts[0])
    for part in parts[1:]:
        br = OxmlElement("w:br")
        run = paragraph.add_run(part)
        # 在 run 开头插入换行（把 br 放到 run 的 rPr 之前）
        run._r.insert(0, br)


def fill_cell(cell, exact, norm, missing):
    paragraphs = list(cell.paragraphs)
    for i, para in enumerate(paragraphs):
        fill_paragraph(para, exact, norm, missing)


def fill_document(doc, data):
    exact, norm = build_lookup(data)
    missing = set()

    # 正文段落
    for para in list(doc.paragraphs):
        fill_paragraph(para, exact, norm, missing)

    # 表格单元格
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                fill_cell(cell, exact, norm, missing)

    return sorted(missing)


def main():
    parser = argparse.ArgumentParser(description="填充 DOCX 简历模板占位符")
    parser.add_argument("--template", "-t", required=True, help="模板 DOCX 路径")
    parser.add_argument("--data", "-d", required=True,
                        help="优化后的简历数据：JSON 文件(.json) 或 JSON 字符串")
    parser.add_argument("--output", "-o", required=True, help="输出 DOCX 路径")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON 报告")
    args = parser.parse_args()

    # 读取数据
    data = {}
    raw = args.data
    if os.path.isfile(raw):
        with open(raw, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            print(json.dumps({"error": f"--data 既不是文件也不是合法 JSON：{raw[:80]}"},
                             ensure_ascii=False))
            sys.exit(1)

    if not isinstance(data, dict):
        print(json.dumps({"error": "--data 必须是对象（字段→内容）"}, ensure_ascii=False))
        sys.exit(1)

    doc = Document(args.template)
    missing = fill_document(doc, data)
    doc.save(args.output)

    report = {
        "output": os.path.abspath(args.output),
        "filled_fields": len(data),
        "missing_placeholders": missing,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"✅ 已生成：{args.output}")
        print(f"   填充字段数：{len(data)}")
        if missing:
            print(f"⚠️ 模板中存在但未提供数据的占位符（已留空）：{', '.join(missing)}")
        else:
            print("✅ 所有占位符均已填充")


if __name__ == "__main__":
    main()
