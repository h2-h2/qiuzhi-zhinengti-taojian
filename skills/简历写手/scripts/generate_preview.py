# generate_preview.py：生成小禹AI中台文件预览链接并获取解析后的 Markdown 内容
# -*- coding: utf-8 -*-
"""
generate_preview.py - 生成小禹AI中台文件预览链接并获取解析后的 Markdown 内容

使用方法:
  python scripts/generate_preview.py --file-id <文件ID> --file-name "文件名.pdf"
  python scripts/generate_preview.py --file-id <文件ID> --file-name "文件名.pdf" --save
  python scripts/generate_preview.py --file-id <文件ID> --file-name "文件名.pdf" --save --output-dir ./output
  python scripts/generate_preview.py --file-info '[["file_id_1.pdf","名称1.pdf"],["file_id_2.docx","名称2.docx"]]' --save
  python scripts/generate_preview.py --file-id <文件ID> --file-name "img" --image-name "图片ID" --save  # 手动获取嵌入图片

--save 保存 Markdown 时自动：
  1. 扫描 MD 中的图片引用 ![](file_id/image_id)
  2. 改写路径为 ![](images/image_id)
  3. 下载所有引用的图片到 images/ 子目录

输出:
  预览链接、Markdown 内容或保存的文件路径
"""

import argparse
import hashlib
import io
import json
import os
import random
import re
import sys
from urllib.parse import quote

# Windows 控制台 UTF-8 输出
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_config, format_file_size


def genk_sign(token, resource_id, image_name, nonce):
    """生成预览签名（参数按 ASCII 排序后拼接，计算 MD5）"""
    params = {
        "token": token,
        "resource_id": resource_id,
        "image_name": image_name,
        "nonce": nonce,
    }
    sorted_keys = sorted(params.keys())
    plain_text = "&".join(f"{key}={params[key]}" for key in sorted_keys)
    return hashlib.md5(plain_text.encode("utf-8")).hexdigest()


def build_preview_url(platform_url, token, resource_id, image_name="", nonce=None):
    """构建预览签名 URL"""
    if nonce is None:
        nonce = str(random.random())
    sign = genk_sign(token, resource_id, image_name, nonce)
    base = f"{platform_url}/api/mx/api/v1/file/_preview"
    url = (
        f"{base}?"
        f"token={quote(token)}"
        f"&resource_id={quote(resource_id)}"
        f"&image_name={quote(image_name)}"
        f"&nonce={quote(nonce)}"
        f"&sign={sign}"
    )
    return url, nonce, sign


def fetch_preview_content(preview_url):
    """请求预览 URL，返回二进制内容"""
    from urllib.request import Request, urlopen

    req = Request(preview_url, method="GET")
    with urlopen(req, timeout=120) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
        return raw


def save_file(data, filepath):
    """将二进制数据写入文件，自动创建目录"""
    os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
    with open(filepath, "wb") as f:
        f.write(data)


# 匹配 Markdown 图片引用：![alt](resource_id/image_name)
# 如 ![img](2025072916_bsrb1mqzuhoyy_lv0.pdf/ca0ace9b6059eb7f46b.jpg)
_IMG_REF_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)\s]+/([^)/]+))\)")


def extract_image_refs(md_text):
    """从 Markdown 文本中提取所有图片引用，返回 [(full_ref, resource_id, image_name), ...]"""
    refs = []
    seen = set()
    for m in _IMG_REF_PATTERN.finditer(md_text):
        full_ref = m.group(2)   # resource_id/image_name
        resource_id = full_ref.rsplit("/", 1)[0]
        image_name = m.group(3)  # 只取文件名部分
        if image_name not in seen:
            seen.add(image_name)
            refs.append((full_ref, resource_id, image_name))
    return refs


def rewrite_image_paths(md_text):
    """将 MD 中的 ![](resource_id/image_name) 改写为 ![](images/image_name)"""
    def _replacer(m):
        alt = m.group(1)
        image_name = m.group(3)
        return f"![{alt}](images/{image_name})"
    return _IMG_REF_PATTERN.sub(_replacer, md_text)


def _guess_image_ext(data):
    """根据文件头字节猜测图片扩展名"""
    if len(data) < 8:
        return ".bin"
    header = data[:8]
    if header[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if header[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if header[:4] == b"RIFF" and len(data) > 12 and data[8:12] == b"WEBP":
        return ".webp"
    if header[:4] == b"GIF8":
        return ".gif"
    if header[:4] == b"II\x2a\x00" or header[:4] == b"MM\x00\x2a":
        return ".tiff"
    if header[:5] == b"<?xml" or header[:4] == b"<svg":
        return ".svg"
    return ".bin"


def download_image(platform_url, token, resource_id, image_name, save_dir):
    """下载单张图片到指定目录，返回保存路径或错误信息"""
    preview_url, _, _ = build_preview_url(platform_url, token, resource_id, image_name)
    data = fetch_preview_content(preview_url)

    # 确定文件名：image_name 如果已有正确扩展名就直接用
    guessed_ext = _guess_image_ext(data).lstrip(".")
    name_ext = os.path.splitext(image_name)[1].lstrip(".").lower()
    if name_ext == guessed_ext:
        final_name = image_name
    else:
        final_name = f"{image_name}.{guessed_ext}"

    save_path = os.path.join(save_dir, final_name)
    save_file(data, save_path)
    return final_name, len(data)


def main():
    parser = argparse.ArgumentParser(
        description="生成小禹AI中台文件预览链接，可获取解析后的 Markdown 内容"
    )
    parser.add_argument("--file-id", "-i", help="单个文件 ID")
    parser.add_argument("--file-name", "-n", help="文件名（用于命名保存文件）")
    parser.add_argument(
        "--file-info",
        "-f",
        help='批量文件信息 JSON 字符串，如 \'[["file_id.pdf","名称.pdf"]]\'',
    )
    parser.add_argument(
        "--image-name",
        help="嵌入图片 ID（手动获取单张图片时使用）",
    )
    parser.add_argument(
        "--save",
        "-s",
        action="store_true",
        help="请求预览 URL 并保存内容到本地",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        default="./preview_output",
        help="保存目录（默认 ./preview_output）",
    )
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    # 收集文件信息列表: [(resource_id, file_name), ...]
    file_list = []
    if args.file_id:
        file_list.append((args.file_id, args.file_name or args.file_id))
    if args.file_info:
        try:
            parsed = json.loads(args.file_info)
            for item in parsed:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    file_list.append((str(item[0]), str(item[1])))
                elif isinstance(item, str):
                    file_list.append((item, item))
        except json.JSONDecodeError as e:
            print(json.dumps({"error": f"file_info JSON 解析失败: {e}"}, ensure_ascii=False))
            sys.exit(1)

    if not file_list:
        print(
            json.dumps(
                {"error": "请指定文件：--file-id <ID> --file-name <名称> 或 --file-info '<JSON>'"},
                ensure_ascii=False,
            )
        )
        sys.exit(1)

    platform_url, token = load_config()
    results = []

    for resource_id, file_name in file_list:
        image_name = args.image_name or ""

        if image_name:
            # ── 手动下载单张图片模式 ──
            preview_url, nonce, sign = build_preview_url(
                platform_url, token, resource_id, image_name
            )
            entry = {
                "resource_id": resource_id,
                "file_name": file_name,
                "image_name": image_name,
                "preview_url": preview_url,
                "nonce": nonce,
                "sign": sign,
            }
            if args.save:
                try:
                    images_dir = os.path.join(args.output_dir, "images")
                    final_name, size = download_image(
                        platform_url, token, resource_id, image_name, images_dir
                    )
                    entry["saved_to"] = os.path.abspath(os.path.join(images_dir, final_name))
                    entry["content_size"] = size
                    entry["content_size_human"] = format_file_size(size)
                except Exception as e:
                    entry["error"] = str(e)
            results.append(entry)

        else:
            # ── 文件内容预览模式 ──
            preview_url, nonce, sign = build_preview_url(
                platform_url, token, resource_id
            )
            entry = {
                "resource_id": resource_id,
                "file_name": file_name,
                "image_name": "",
                "preview_url": preview_url,
                "nonce": nonce,
                "sign": sign,
            }
            if args.save:
                try:
                    data = fetch_preview_content(preview_url)
                    entry["content_size"] = len(data)
                    entry["content_size_human"] = format_file_size(len(data))

                    # 解码 MD 内容
                    md_text = data.decode("utf-8", errors="replace")

                    # 提取图片引用
                    img_refs = extract_image_refs(md_text)
                    entry["images_found"] = len(img_refs)

                    # 改写图片路径：![](resource_id/img) → ![](images/img)
                    md_text = rewrite_image_paths(md_text)

                    # 保存改写后的 MD 文件
                    base = os.path.splitext(file_name)[0] if file_name else resource_id
                    md_path = os.path.join(args.output_dir, f"{base}.md")
                    save_file(md_text.encode("utf-8"), md_path)
                    entry["saved_to"] = os.path.abspath(md_path)

                    # 下载所有引用的图片
                    if img_refs:
                        images_dir = os.path.join(args.output_dir, "images")
                        downloaded = 0
                        failed = 0
                        for _, img_res_id, img_name in img_refs:
                            try:
                                final_name, _ = download_image(
                                    platform_url, token, img_res_id, img_name, images_dir
                                )
                                downloaded += 1
                            except Exception as e:
                                failed += 1
                                entry.setdefault("image_errors", []).append(
                                    {"image": img_name, "error": str(e)}
                                )
                        entry["images_downloaded"] = downloaded
                        entry["images_failed"] = failed

                except Exception as e:
                    entry["error"] = str(e)
            results.append(entry)

    # ── 输出 ──
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    for r in results:
        if not args.save:
            # 仅链接模式
            print(f"文件名:     {r['file_name']}")
            if r.get("image_name"):
                print(f"图片ID:     {r['image_name']}")
            print(f"预览链接:   {r['preview_url']}")
        elif "error" in r:
            print(f"❌ {r['file_name']} 获取失败: {r['error']}")
        else:
            print(f"文件名:     {r['file_name']}")
            print(f"内容大小:   {r['content_size_human']}")
            print(f"保存路径:   {r['saved_to']}")
            if "images_found" in r:
                total = r["images_found"]
                ok = r.get("images_downloaded", 0)
                fail = r.get("images_failed", 0)
                print(f"图片:       共 {total} 张，成功 {ok} 张，失败 {fail} 张")
                if fail:
                    for err in r.get("image_errors", []):
                        print(f"  ⚠ {err['image']}: {err['error']}")


if __name__ == "__main__":
    main()
