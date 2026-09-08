# list_files.py：列举小禹AI中台知识库或文件夹内的文件
# -*- coding: utf-8 -*-
"""
list_files.py - 列举小禹AI中台知识库或文件夹内的文件

使用方法:
  python list_files.py --parent-id <知识库ID或文件夹ID>
  python list_files.py --parent-id <ID> --sort-by lastTime,0   # 按更新时间倒序
  python list_files.py --parent-id <ID> --json                  # 输出原始 JSON

输出:
  文件列表（表格或 JSON）
"""

import argparse
import json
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


# 文件类型图标映射
FILE_TYPE_ICONS = {
    0: "📁",   # 文件夹
    2: "📄",   # 文档类 (pdf)
    4: "🎬",   # 视频
    3: "🎵",   # 音频
    1: "🖼️",  # 图片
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


def list_files(platform_url, token, parent_id, sort_by="name", with_path_name=True, mode=0):
    """列举文件"""
    path = "/api/as/file/listLink"
    body = {
        "parentId": parent_id,
        "sortBy": sort_by,
        "withPathName": str(with_path_name).lower(),
        "mode": mode,
    }
    return api_request(platform_url, token, path, body)


def get_file_icon(item):
    """根据文件类型和扩展名获取图标"""
    if item.get("isdir"):
        return "📁"
    ext = item.get("ext", "").lower()
    return EXT_ICONS.get(ext, FILE_TYPE_ICONS.get(item.get("file_type", -1), "📎"))


def format_duration(seconds):
    """格式化音视频时长"""
    if not seconds:
        return ""
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def main():
    parser = argparse.ArgumentParser(description="列举小禹AI中台知识库或文件夹内的文件")
    parser.add_argument("--parent-id", "-i", required=True, help="知识库ID或文件夹ID")
    parser.add_argument("--sort-by", "-s", default="name", help="排序规则：name/lastTime/filesize，可加逗号和0/1表示顺序（默认name）")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    platform_url, token = load_config()
    result = list_files(platform_url, token, args.parent_id, sort_by=args.sort_by)

    if result.get("code") != 200:
        print(json.dumps({"error": result.get("msg", "请求失败")}, ensure_ascii=False))
        sys.exit(1)

    items = result.get("result", [])
    total = result.get("total", 0)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        # 显示路径
        if items and items[0].get("link", {}).get("fullpathName"):
            path_name = items[0]["link"]["fullpathName"]
            # 取父路径
            parts = path_name.rsplit("/", 1)
            if len(parts) > 1:
                print(f"当前路径: {parts[0]}\n")

        print(f"共 {total} 个项目：\n")
        print(f"{'序号':<6}{'':<4}{'文件名':<45}{'类型':<8}{'大小':<12}{'时长':<10}{'文件ID':<50}")
        print("-" * 135)

        for i, item in enumerate(items, 1):
            icon = get_file_icon(item)
            name = item.get("filename_KeywordIkPinyin", "")[:43]
            ext = item.get("ext", "-") if not item.get("isdir") else "文件夹"
            size = format_file_size(item.get("file_size", 0)) if not item.get("isdir") else "-"
            duration = ""
            media = item.get("mediaInfoTable")
            if media and media.get("duration"):
                duration = format_duration(media["duration"])
            file_id = item.get("file_id", "")
            print(f"{i:<6}{icon:<4}{name:<45}{ext:<8}{size:<12}{duration:<10}{file_id:<50}")

        print(f"\n提示: 文件夹的 file_id 可作为 --parent-id 继续钻取子目录")


if __name__ == "__main__":
    main()
