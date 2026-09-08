# search_files.py：根据关键词在小禹AI中台知识库中模糊或精准查询文件
# -*- coding: utf-8 -*-
"""
search_files.py - 根据关键词在小禹AI中台知识库中模糊或精准查询文件

使用方法:
  python search_files.py --keyword "获奖 PDF"                    # 模糊查询（默认）
  python search_files.py --keyword "获奖" --precise              # 精准查询
  python search_files.py --keyword "PDF" --file-type 2           # 只查文档类型
  python search_files.py --keyword "发票" --kb-id <知识库ID>     # 限定某个知识库
  python search_files.py --keyword "报告" --page 2 --page-size 50
  python search_files.py --keyword "报告" --sort 1               # 按上传时间倒序
  python search_files.py --keyword "报告" --json                 # 输出原始 JSON

输出:
  文件列表（表格或 JSON）
"""

import argparse
import json
import random
import string
import sys
import os
import io

# Windows 控制台 UTF-8 输出
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_config, api_request, format_file_size


# 文件类型图标映射（与 list_files.py 一致）
FILE_TYPE_ICONS = {
    0: "📎",   # 其他
    1: "🖼️",  # 图片
    2: "📄",   # 文档
    3: "🎵",   # 音频
    4: "🎬",   # 视频
}
EXT_ICONS = {
    "pdf": "📄", "doc": "📝", "docx": "📝",
    "xls": "📊", "xlsx": "📊", "ppt": "📊", "pptx": "📊",
    "mp4": "🎬", "avi": "🎬", "mov": "🎬", "mkv": "🎬",
    "mp3": "🎵", "wav": "🎵", "flac": "🎵",
    "jpg": "🖼️", "jpeg": "🖼️", "png": "🖼️", "gif": "🖼️",
    "zip": "📦", "rar": "📦", "7z": "📦",
    "txt": "📃", "md": "📃", "csv": "📃",
}

SORT_LABELS = {
    0: "默认",
    1: "上传时间↓",
    2: "上传时间↑",
    3: "文件大小↓",
    4: "文件大小↑",
}


def get_file_icon(item):
    """根据文件类型和扩展名获取图标"""
    if item.get("isdir"):
        return "📁"
    ext = item.get("ext", "").lower()
    return EXT_ICONS.get(ext, FILE_TYPE_ICONS.get(item.get("file_type", -1), "📎"))


def search_files(platform_url, token, keyword, is_precise=True, file_types=None,
                 sort=0, page=1, page_size=20, kb_ids=None):
    """搜索知识库文件"""
    path = "/api/as/file/publicSearch"

    # 生成6位随机 key
    rand_key = "".join(random.choices(string.digits + string.ascii_lowercase, k=6))

    # 构建 newWords
    if is_precise:
        # 精准搜索：整个关键词作为一个词
        new_words = [keyword]
    else:
        # 模糊搜索：按空格拆分关键词
        new_words = keyword.split()

    body = {
        "secondKeyword": [
            {
                "keyword": keyword,
                "key": rand_key
            }
        ],
        "fileType": file_types or ["0", "1", "2", "3", "4"],
        "sort": sort,
        "page": page,
        "pageSize": page_size,
        "lParentIds": kb_ids or [],
        "isPrecise": 1 if is_precise else 0,
        "onlyknowledgeBase": True,
        "newWords": new_words,
    }

    return api_request(platform_url, token, path, body)


def main():
    parser = argparse.ArgumentParser(description="根据关键词在小禹AI中台知识库中查询文件")
    parser.add_argument("--keyword", "-k", required=True, help="搜索关键词")
    parser.add_argument("--precise", "-p", action="store_true",
                        help="精准搜索（默认模糊搜索，按空格拆分关键词）")
    parser.add_argument("--file-type", "-t", nargs="+",
                        choices=["0", "1", "2", "3", "4"],
                        help="文件类型过滤：0其他 1图片 2文档 3音频 4视频，可多选")
    parser.add_argument("--sort", "-s", type=int, default=0,
                        choices=[0, 1, 2, 3, 4],
                        help="排序：0默认 1上传时间↓ 2上传时间↑ 3文件大小↓ 4文件大小↑")
    parser.add_argument("--kb-id", "-K", nargs="+",
                        help="限定搜索的知识库ID（可多个）")
    parser.add_argument("--page", type=int, default=1, help="页码（默认1）")
    parser.add_argument("--page-size", type=int, default=20, help="每页条数（默认20）")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    platform_url, token = load_config()

    result = search_files(
        platform_url, token,
        keyword=args.keyword,
        is_precise=args.precise,
        file_types=args.file_type,
        sort=args.sort,
        page=args.page,
        page_size=args.page_size,
        kb_ids=args.kb_id,
    )

    if result.get("code") != 200:
        print(json.dumps({"error": result.get("msg", "请求失败")}, ensure_ascii=False))
        sys.exit(1)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    items = result.get("result", [])
    total = result.get("total", 0)
    mode_label = "精准" if args.precise else "模糊"
    sort_label = SORT_LABELS.get(args.sort, "默认")

    print(f"🔍 搜索: \"{args.keyword}\" ({mode_label}模式, {sort_label})")
    print(f"📊 共 {total} 条结果（第 {args.page} 页，每页 {args.page_size} 条）\n")

    if not items:
        print("没有找到匹配的文件。")
        return

    print(f"{'序号':<6}{'图标':<4}{'文件名':<35}{'大小':<12}{'扩展名':<8}{'路径':<40}")
    print("-" * 105)

    for i, item in enumerate(items, 1):
        icon = get_file_icon(item)
        name = item.get("filename_KeywordIkPinyin", "未知")[:33]
        size = format_file_size(item.get("file_size", 0))
        ext = item.get("ext", "").upper()
        path_name = ""
        link = item.get("link")
        if link:
            path_name = (link.get("fullpathName") or "")[:38]

        print(f"{i:<6}{icon:<4}{name:<35}{size:<12}{ext:<8}{path_name:<40}")


if __name__ == "__main__":
    main()
