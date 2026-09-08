# generate_download_url.py：生成小禹AI中台文件下载链接
# -*- coding: utf-8 -*-
"""
generate_download_url.py - 生成小禹AI中台文件下载链接

使用方法:
  python generate_download_url.py --file-id <文件ID>
  python generate_download_url.py --file-id <文件ID> --status 1   # 获取转码文件
  python generate_download_url.py --file-ids <ID1> <ID2> <ID3>    # 批量生成

输出:
  文件下载信息（含签名 URL，有效期 3 小时）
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


def generate_download_url(platform_url, token, file_id, status=0):
    """获取文件下载链接"""
    path = "/api/as/file/initFileDownload"
    body = {
        "fileId": file_id,
        "status": status,
    }
    return api_request(platform_url, token, path, body)


def main():
    parser = argparse.ArgumentParser(description="生成小禹AI中台文件下载链接")
    parser.add_argument("--file-id", "-i", help="单个文件ID")
    parser.add_argument("--file-ids", "-I", nargs="+", help="多个文件ID（批量）")
    parser.add_argument("--status", "-s", type=int, default=0, help="文件类型：0=原文件（默认），1=转码文件，-1=由配置获取")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    # 收集所有 file_id
    file_ids = []
    if args.file_id:
        file_ids.append(args.file_id)
    if args.file_ids:
        file_ids.extend(args.file_ids)

    if not file_ids:
        print(json.dumps({"error": "请指定文件ID：--file-id <ID> 或 --file-ids <ID1> <ID2> ..."}, ensure_ascii=False))
        sys.exit(1)

    platform_url, token = load_config()
    results = []

    for fid in file_ids:
        result = generate_download_url(platform_url, token, fid, status=args.status)
        if result.get("code") != 200:
            results.append({"file_id": fid, "error": result.get("msg", "请求失败")})
        else:
            results.append({
                "file_id": fid,
                "file_name": result["result"]["fileName"],
                "file_size": result["result"]["file_size"],
                "file_size_human": format_file_size(result["result"]["file_size"]),
                "download_url": result["result"]["signatureUrl"],
            })

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    elif len(results) == 1:
        r = results[0]
        if "error" in r:
            print(f"❌ 文件 {r['file_id']} 获取失败: {r['error']}")
        else:
            print(f"文件名: {r['file_name']}")
            print(f"大小:   {r['file_size_human']}")
            print(f"链接:   {r['download_url']}")
            print(f"\n⏰ 链接有效期 3 小时")
    else:
        print(f"共生成 {len(results)} 个下载链接：\n")
        print(f"{'序号':<6}{'文件名':<45}{'大小':<12}{'状态':<8}")
        print("-" * 71)
        for i, r in enumerate(results, 1):
            if "error" in r:
                print(f"{i:<6}{r['file_id'][:43]:<45}{'-':<12}{'❌ 失败':<8}")
            else:
                print(f"{i:<6}{r['file_name'][:43]:<45}{r['file_size_human']:<12}{'✅':<8}")

        print()
        for i, r in enumerate(results, 1):
            if "download_url" in r:
                print(f"[{i}] {r['file_name']}")
                print(f"    {r['download_url']}")
                print()

        print(f"⏰ 所有链接有效期 3 小时")


if __name__ == "__main__":
    main()
