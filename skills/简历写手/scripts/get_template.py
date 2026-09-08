# get_template.py：从小禹AI中台知识库下载简历模板 DOCX 到本地
# -*- coding: utf-8 -*-
"""
get_template.py - 从小禹AI中台知识库下载简历模板 DOCX 到本地

用法:
  python get_template.py --file-id <文件ID> --output 模板.docx
  python get_template.py --file-id <文件ID>                  # 用平台原名保存
  python get_template.py --file-id <文件ID> --status 0 --json

说明:
  - 复用 GetXiaoyuAIToken 的 config.json（token + platform_url）
  - 调用 /api/as/file/initFileDownload 拿签名下载链接（3 小时有效），立即下载
  - 模板清单请用本技能的 search_knowledge_bases.py + list_files.py 查看
"""

import argparse
import json
import os
import sys
import io

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_config, api_request

try:
    from urllib.request import urlopen, Request
    from urllib.error import URLError, HTTPError
except ImportError:
    pass


def download(signature_url):
    """下载签名 URL（独立存储端口，兼容自签证书）"""
    req = Request(signature_url, headers={"User-Agent": "resume-writer"})
    try:
        with urlopen(req, timeout=120) as resp:
            return resp.read()
    except URLError:
        import ssl
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with urlopen(req, timeout=120, context=ctx) as resp:
            return resp.read()


# ---------------------------------------------------------------------------
# 降级：非校园内网（下载存储不可达）→ 预览接口拿 Markdown → 输出 HTML（豆包转 Word）
# ---------------------------------------------------------------------------

def _md_to_html(md_text):
    """把模板 Markdown 简单渲染为带版式的 HTML（供豆包转 Word）。"""
    import html as html_mod
    lines = md_text.splitlines()
    out = ["<div style='font-family:微软雅黑, sans-serif; font-size:12pt; line-height:1.7; "
           "color:#222; max-width:820px; margin:0 auto; padding:16px;'>"]
    in_list = False
    for line in lines:
        s = line.strip()
        if not s:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        if s.startswith("```"):
            out.append("<pre style='background:#f5f5f5;padding:8px;border-radius:4px;'>"
                       + html_mod.escape(s) + "</pre>")
        elif s.startswith("###"):
            out.append(f"<h3 style='margin:14px 0 6px;color:#1F3A5F;'>{html_mod.escape(s[3:].strip())}</h3>")
        elif s.startswith("##"):
            out.append(f"<h2 style='margin:16px 0 8px;color:#1F3A5F;border-bottom:2px solid #1F3A5F;"
                       f"padding-bottom:4px;'>{html_mod.escape(s[2:].strip())}</h2>")
        elif s.startswith("#"):
            out.append(f"<h1 style='text-align:center;color:#1F3A5F;'>{html_mod.escape(s[1:].strip())}</h1>")
        elif s.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{html_mod.escape(s[2:].strip())}</li>")
        elif s.startswith(">"):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<blockquote style='border-left:3px solid #ccc;margin:6px 0;padding:4px 10px;"
                       f"color:#555;'>{html_mod.escape(s[1:].strip())}</blockquote>")
        elif s.startswith("![") and "](" in s:
            alt_end = s.find("](")
            alt = s[2:alt_end]
            src = s[alt_end + 2:].rstrip(")")
            out.append(f"<p><img src='{src}' alt='{html_mod.escape(alt)}' style='max-width:100%;'/></p>")
        elif s.startswith("|"):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p style='font-family:monospace;font-size:11pt;'>{html_mod.escape(s)}</p>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{html_mod.escape(s)}</p>")
    if in_list:
        out.append("</ul>")
    out.append("</div>")
    return "\n".join(out)


def fallback_preview_html(platform_url, token, file_id, file_name, html_path):
    """下载不可达时的降级：预览接口取 Markdown → 图片 base64 内嵌 → 自包含 HTML。

    返回 (html_path, size_bytes, images_ok, images_fail)。
    """
    import base64
    import generate_preview as gp

    preview_url, _, _ = gp.build_preview_url(platform_url, token, file_id)
    data = gp.fetch_preview_content(preview_url)
    md_text = data.decode("utf-8", errors="replace")

    images_ok = images_fail = 0
    for full_ref, res_id, img_name in gp.extract_image_refs(md_text):
        try:
            img_url, _, _ = gp.build_preview_url(platform_url, token, res_id, img_name)
            img_data = gp.fetch_preview_content(img_url)
            ext = gp._guess_image_ext(img_data).lstrip(".")
            b64 = base64.b64encode(img_data).decode("ascii")
            md_text = md_text.replace(full_ref, f"data:image/{ext};base64,{b64}")
            images_ok += 1
        except Exception:
            images_fail += 1

    html_doc = (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\"/>\n"
        f"<title>{file_name}（简历模板预览）</title></head>\n<body>\n"
        f"{_md_to_html(md_text)}\n</body></html>"
    )
    os.makedirs(os.path.dirname(os.path.abspath(html_path)), exist_ok=True)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_doc)
    return html_path, len(html_doc.encode("utf-8")), images_ok, images_fail


def _report_fallback(args, platform_url, token, file_name, error):
    """下载失败 → 降级输出 HTML，返回报告 dict（统一由 main 打印）。"""
    base = os.path.splitext(os.path.basename(args.output or file_name or args.file_id))[0]
    out_dir = os.path.dirname(os.path.abspath(args.output)) if args.output else "."
    html_path = os.path.join(out_dir, base + ".html")
    try:
        html_path, size, ok, fail = fallback_preview_html(
            platform_url, token, args.file_id, file_name, html_path)
        return {
            "mode": "html_fallback",
            "file_id": args.file_id,
            "file_name": file_name,
            "reason": f"DOCX 下载不可达（非校园内网/存储节点受限）：{error}",
            "html_path": os.path.abspath(html_path),
            "html_size_bytes": size,
            "images_ok": ok,
            "images_fail": fail,
            "hint": "请把上方 HTML 文件内容复制给豆包：点「快速」→「切换工作任务」→「HTML 转 Word」，即可得到 Word 版模板",
        }
    except Exception as e:
        return {"mode": "html_fallback", "file_id": args.file_id, "error": f"降级失败: {e}"}


def main():
    parser = argparse.ArgumentParser(description="下载小禹知识库简历模板")
    parser.add_argument("--file-id", "-i", required=True, help="知识库文件 ID")
    parser.add_argument("--output", "-o", help="本地保存路径（默认用平台文件名）")
    parser.add_argument("--status", "-s", type=int, default=0,
                        help="文件类型：0=原文件（默认） 1=转码文件 -1=由配置")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    platform_url, token = load_config()

    # 1) 拿签名下载链接
    res = api_request(platform_url, token, "/api/as/file/initFileDownload",
                      {"fileId": args.file_id, "status": args.status})
    if res.get("code") != 200 or "result" not in res:
        print(json.dumps({"error": "获取下载链接失败", "detail": res},
                         ensure_ascii=False))
        sys.exit(1)

    result = res["result"]
    signature_url = result.get("signatureUrl")
    file_name = result.get("fileName", f"{args.file_id}.docx")
    if not signature_url:
        print(json.dumps({"error": "下载链接为空", "detail": result}, ensure_ascii=False))
        sys.exit(1)

    # 2) 下载（非校园内网时签名 URL 指向内网存储，可能不可达 → 降级输出 HTML）
    try:
        data = download(signature_url)
    except Exception as e:
        report = _report_fallback(args, platform_url, token, file_name, e)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            if "html_path" in report:
                print(f"⚠️ DOCX 下载不可达（非校园内网/存储节点受限）：{e}")
                print(f"→ 已降级输出 HTML 模板：{report['html_path']}（{report['html_size_bytes']} 字节，"
                      f"图片 {report['images_ok']} 张内嵌）")
                print(f"→ 请复制该 HTML 文件内容给豆包：点「快速」→「切换工作任务」→「HTML 转 Word」即可转成 Word 版模板")
            else:
                print(json.dumps(report, ensure_ascii=False))
        sys.exit(0)

    # 3) 保存
    out_path = args.output or file_name
    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)

    report = {
        "file_id": args.file_id,
        "file_name": file_name,
        "saved_to": os.path.abspath(out_path),
        "size_bytes": len(data),
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"✅ 已下载模板：{os.path.abspath(out_path)} ({len(data)} 字节)")


if __name__ == "__main__":
    main()
