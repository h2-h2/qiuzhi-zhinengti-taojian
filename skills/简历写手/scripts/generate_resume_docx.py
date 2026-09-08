# generate_resume_docx.py：由 LLM 优化后的结构化简历数据，直接生成干净专业的 DOCX
# -*- coding: utf-8 -*-
"""
generate_resume_docx.py - 由 LLM 优化后的结构化简历数据，直接生成干净专业的 DOCX

用法:
  python generate_resume_docx.py --data 优化数据.json --output 简历.docx
  python generate_resume_docx.py --data @优化数据.json --output 简历.docx
  python generate_resume_docx.py --data '{...}' --output 简历.docx --style compact
  python generate_resume_docx.py --data '{...}' --output 简历.docx --photo 照片.png
  python generate_resume_docx.py --data @优化数据.json --output 简历.docx --output-md 岗位猎手/assets/resume.live.md  # 同时落盘 Markdown（供岗位猎手评分/聊天小能手招呼语共享）

设计说明（重要 - 与知识库实际形态对齐）:
  小禹AI中台知识库里的"简历模版"实际上是【真实范例简历 + 写作指南】集合，
  并非带 {{占位符}} 的空白模板。因此本技能不再依赖"占位符填充"，
  而是由 LLM 读取模板/指南学习风格后，把用户原始信息优化成结构化数据，
  再用本脚本从零生成一份干净、可编辑、排版专业的 DOCX。
  如果某个模板确实带有 {{占位符}}，仍可用 fill_docx.py 走占位符分支。

数据结构（resume_data_schema）:
{
  "姓名": "张三",                 # 必填，写入信息栏首字段（顶部大标题固定为「个人简历」，不用姓名做标题）
  "电话": "138-0000-0000",         # 可选
  "邮箱": "z@x.com",               # 可选
  "所在地": "广州",                # 可选
  "求职意向": "前端开发工程师",     # 可选
  "sections": [                    # 主体：有序区块列表（推荐，顺序即排版顺序）
    {
      "title": "教育背景",
      "lines": [
        "2021.09-2025.06  西安电子科技大学  计算机科学与技术 / 本科",
        "· GPA 3.8/4.0，专业排名前 15%",
        "· 主修：数据结构、操作系统、数据库原理、计算机网络"
      ]
    },
    {
      "title": "工作经历",
      "lines": [
        "2023.07-2023.09  字节跳动  软件研发实习生",
        "· 主导 XXX 模块重构，首屏加载 3.2s→1.1s（-66%）",
        "· 搭建组件库，复用率 70%，迭代效率提升 40%"
      ]
    }
  ],
  # 兼容写法：用对象而不是数组，键即区块标题
  # "sections": { "教育背景": ["...","..."], "工作经历": ["...","..."] }
  # 兼容写法：顶层直接放区块（无 sections 时）
  # "教育背景": ["...","..."], "工作经历": ["...","..."], "技能特长": ["..."]
}

渲染规则（通用款式1·淡蓝色单栏）:
  - 顶部大标题固定为「个人简历」（32pt 居中加粗，淡蓝 #7EA0C3，Normal 样式，不进导航窗格）
  - 信息栏（小号居中灰字）：姓名 | 电话 | 邮箱 | 所在地 | 求职意向
  - 每个 section：淡蓝底条 + 白字 12pt 标题，其下逐行渲染（正文 10pt 深灰 #414141）
  - 行以 "·" 或 "-" 或 "*" 开头 → 渲染为项目符号；其余为普通段落
  - 行内换行符 \\n 会拆成多行
"""

import argparse
import io
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# 主题色（通用款式1·淡蓝色，清新专业）
ACCENT = RGBColor(0x7E, 0xA0, 0xC3)   # 淡蓝主色（标题/章节条底）
DARK = RGBColor(0x41, 0x41, 0x41)     # 正文深灰
GREY = RGBColor(0x66, 0x66, 0x66)     # 联系行灰
BODY = RGBColor(0x41, 0x41, 0x41)

SECTION_ORDER = [
    "教育背景", "实习经历", "工作经历", "项目经历", "校园经历",
    "技能特长", "专业技能", "荣誉奖项", "获奖情况", "自我评价", "其他",
]
BULLET_PREFIXES = ("·", "-", "*", "•", "—")


def set_cjk_font(run, name="微软雅黑"):
    """给 run 设置中英文通用字体（保证中文不乱码）"""
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


def add_bottom_border(paragraph, color="7EA0C3", size="6"):
    """给段落底部加一条主题色细线（用作 section 标题分隔）"""
    ppr = paragraph._element.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), size)
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), color)
    p_bdr.append(bottom)
    ppr.append(p_bdr)


def shade_paragraph(paragraph, fill="7EA0C3"):
    """给整段加底色（用作章节条/标题条背景）"""
    ppr = paragraph._element.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def build_sections(data):
    """把多种兼容写法统一成 [(title, [lines]), ...] 列表，顺序稳定"""
    sections = []
    if isinstance(data.get("sections"), list):
        for item in data["sections"]:
            if isinstance(item, dict):
                title = item.get("title", "")
                lines = item.get("lines") or item.get("items") or []
                if isinstance(lines, str):
                    lines = [lines]
                sections.append((title, list(lines)))
    elif isinstance(data.get("sections"), dict):
        for title, lines in data["sections"].items():
            if isinstance(lines, str):
                lines = [lines]
            sections.append((str(title), list(lines)))

    if not sections:
        # 兼容：顶层直接放区块
        used = set()
        # 先按固定顺序
        for key in SECTION_ORDER:
            if key in data and key not in used:
                v = data[key]
                if isinstance(v, str):
                    v = [v]
                sections.append((key, list(v)))
                used.add(key)
        # 再放其余顶层键（排除已知元字段）
        meta = {"姓名", "电话", "邮箱", "所在地", "求职意向", "name", "phone",
                "email", "location", "objective", "photo", "头像", "头像路径",
                "sections"}
        for k, v in data.items():
            if k in used or k in meta:
                continue
            if isinstance(v, (list, str)):
                if isinstance(v, str):
                    v = [v]
                sections.append((k, list(v)))
                used.add(k)
    return sections


def append_line(doc, text, is_bullet, style_name, size, color):
    """追加一行（支持行内 \\n 拆多行）；返回最后一段"""
    last = None
    for sub in str(text).split("\n"):
        sub = sub.rstrip()
        if not sub.strip():
            continue
        p = doc.add_paragraph(style=style_name) if style_name else doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.space_before = Pt(0)
        run = p.add_run(sub)
        run.font.size = Pt(size)
        run.font.color.rgb = color
        set_cjk_font(run)
        if is_bullet:
            p.style = doc.styles["List Bullet"] if "List Bullet" in doc.styles else p.style
            # 用普通段落 + 行内圆点更可控
            p.text = ""
            run = p.add_run("• " + sub.lstrip("·-*•— ").strip())
            run.font.size = Pt(size)
            run.font.color.rgb = color
            set_cjk_font(run)
        last = p
    return last


def render_markdown(data):
    """把结构化简历数据渲染成 Markdown 文本（供岗位猎手评分/聊天小能手招呼语共享）。

    输出格式：
      # 姓名
      求职意向：xxx | 电话：xxx | 邮箱：xxx | 所在地：xxx
      ## 教育背景
      - 2021.09-2025.06 ...
      ## 工作经历
      - 2023.07-2023.09 ...
    """
    lines = []
    name = data.get("姓名") or data.get("name") or ""
    if name:
        lines.append(f"# {name}")
    contact = []
    for key, label in [("求职意向", "求职意向"), ("电话", "电话"), ("邮箱", "邮箱"), ("所在地", "所在地")]:
        val = data.get(key)
        if val:
            contact.append(f"{label}：{val}")
    if contact:
        lines.append(" | ".join(contact))
    for title, sec_lines in build_sections(data):
        if not title and not sec_lines:
            continue
        lines.append("")
        lines.append(f"## {title}")
        for line in sec_lines:
            text = str(line).strip()
            if not text:
                continue
            if text.startswith(BULLET_PREFIXES):
                lines.append(f"- {text.lstrip('·-*•— ').strip()}")
            else:
                lines.append(text)
    return "\n".join(lines)


def generate(data, output, style="standard", photo=None, output_md=None):
    doc = Document()

    # 页边距（窄，留更多内容空间）
    for section in doc.sections:
        section.top_margin = Cm(1.3)
        section.bottom_margin = Cm(1.3)
        section.left_margin = Cm(1.5)
        section.right_margin = Cm(1.5)

    # 默认正文样式
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    name = data.get("姓名") or data.get("name") or ""
    # 简历大标题（固定为「个人简历」，绝不用姓名 / 求职意向做大标题；通用款式1·淡蓝色 32pt）
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("个人简历")
    r.bold = True
    r.font.size = Pt(30)
    r.font.color.rgb = ACCENT
    set_cjk_font(r)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.space_before = Pt(2)

    # 头部信息栏：姓名（加粗）与 求职意向/电话/邮箱/所在地 同行内联（灰色小字，| 分隔）
    contact = []
    for key, label in [("求职意向", "求职意向"), ("电话", "电话"), ("邮箱", "邮箱"),
                       ("所在地", "所在地"), ("location", "所在地"),
                       ("phone", "电话"), ("email", "邮箱"), ("objective", "求职意向")]:
        val = data.get(key)
        if val:
            contact.append(f"{label}：{val}" if key in ("求职意向", "objective", "所在地", "location") else str(val))
    cp = doc.add_paragraph()
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if name:
        nr = cp.add_run(name)
        nr.bold = True
        nr.font.size = Pt(9.5)
        set_cjk_font(nr)
    if contact:
        if name:
            sep = cp.add_run("  |  ")
            sep.font.size = Pt(9.5)
            sep.font.color.rgb = GREY
            set_cjk_font(sep)
        cr = cp.add_run("  |  ".join(contact))
        cr.font.size = Pt(9.5)
        cr.font.color.rgb = GREY
        set_cjk_font(cr)
    cp.paragraph_format.space_after = Pt(6)

    # 头像（可选，放在联系行下方居中小图）
    if photo and os.path.exists(photo):
        try:
            ip = doc.add_paragraph()
            ip.alignment = WD_ALIGN_PARAGRAPH.CENTER
            ip.add_run().add_picture(photo, width=Cm(2.6))
            ip.paragraph_format.space_after = Pt(4)
        except Exception:
            pass

    body_size = 10 if style == "standard" else 9.5
    for title, lines in build_sections(data):
        if not title and not lines:
            continue
        # section 标题：通用款式1 风格——淡蓝底条 + 白字
        hp = doc.add_paragraph()
        hr = hp.add_run(title)
        hr.bold = True
        hr.font.size = Pt(12)
        hr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        set_cjk_font(hr)
        shade_paragraph(hp, "7EA0C3")
        hp.paragraph_format.space_before = Pt(6)
        hp.paragraph_format.space_after = Pt(3)
        hp.paragraph_format.left_indent = Pt(4)
        # 内容
        for line in lines:
            is_bullet = str(line).strip().startswith(BULLET_PREFIXES)
            append_line(doc, line, is_bullet, None, body_size, BODY)

    doc.save(output)
    # 统计
    n_sections = len(build_sections(data))
    rep = {"output": os.path.abspath(output), "sections": n_sections,
           "name": name, "size_bytes": os.path.getsize(output)}
    # 同时落盘 Markdown（共享给岗位猎手评分 / 聊天小能手招呼语）
    if output_md:
        md_text = render_markdown(data)
        md_dir = os.path.dirname(os.path.abspath(output_md))
        if md_dir and not os.path.exists(md_dir):
            os.makedirs(md_dir, exist_ok=True)
        with open(output_md, "w", encoding="utf-8") as f:
            f.write(md_text)
        rep["md_output"] = os.path.abspath(output_md)
        rep["md_size_bytes"] = len(md_text.encode("utf-8"))
    return rep


def main():
    parser = argparse.ArgumentParser(description="由结构化数据生成简历 DOCX")
    parser.add_argument("--data", "-d", required=True,
                        help="简历数据 JSON：字符串，或 @文件路径")
    parser.add_argument("--output", "-o", required=True, help="输出 docx 路径")
    parser.add_argument("--style", "-s", default="standard",
                        choices=["standard", "compact"], help="排版密度")
    parser.add_argument("--photo", "-p", help="可选：证件照本地路径（嵌入）")
    parser.add_argument("--output-md", "-m", default="",
                        help="可选：同时输出 Markdown 到该路径（共享给岗位猎手评分/聊天小能手招呼语，如 岗位猎手/assets/resume.live.md）")
    parser.add_argument("--json", "-j", action="store_true", help="输出 JSON 结果")
    args = parser.parse_args()

    raw = args.data
    if raw.startswith("@"):
        with open(raw[1:], "r", encoding="utf-8") as f:
            raw = f.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        print(json.dumps({"error": f"JSON 解析失败: {e}"}, ensure_ascii=False))
        sys.exit(1)

    if not isinstance(data, dict):
        print(json.dumps({"error": "data 必须是对象"}, ensure_ascii=False))
        sys.exit(1)
    if not data.get("姓名") and not data.get("name"):
        print(json.dumps({"error": "缺少必填字段 姓名/name"}, ensure_ascii=False))
        sys.exit(1)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    rep = generate(data, args.output, style=args.style, photo=args.photo,
                   output_md=args.output_md or None)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f"✅ 已生成简历：{rep['output']}（{rep['sections']} 个区块，{rep['size_bytes']} 字节）")
        if rep.get("md_output"):
            print(f"📄 已同步 Markdown：{rep['md_output']}（{rep['md_size_bytes']} 字节）")


if __name__ == "__main__":
    main()
