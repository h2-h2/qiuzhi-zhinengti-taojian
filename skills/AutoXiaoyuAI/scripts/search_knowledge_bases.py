# search_knowledge_bases.py：搜索/列举小禹AI中台知识库
# -*- coding: utf-8 -*-
"""
search_knowledge_bases.py - 搜索/列举小禹AI中台知识库

使用方法:
  python search_knowledge_bases.py                    # 列举我的知识库（默认第1页，每页20条）
  python search_knowledge_bases.py --keyword "关键词"  # 按关键词搜索
  python search_knowledge_bases.py --page 2 --page-size 50
  python search_knowledge_bases.py --all              # 列举全部知识库（自动分页）

输出:
  JSON 格式的知识库列表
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


def search_knowledge_bases(platform_url, token, keyword=None, page=1, page_size=20, list_my=True):
    """搜索知识库"""
    path = "/api/app/at/api/v1/knowledge-bases:search"
    body = {
        "list_my": list_my,
        "page": page,
        "page_size": page_size,
    }
    if keyword:
        body["keyword"] = keyword

    return api_request(platform_url, token, path, body)


def main():
    parser = argparse.ArgumentParser(description="搜索/列举小禹AI中台知识库")
    parser.add_argument("--keyword", "-k", default=None, help="搜索关键词")
    parser.add_argument("--page", "-p", type=int, default=1, help="页码（默认1）")
    parser.add_argument("--page-size", "-s", type=int, default=20, help="每页条数（默认20）")
    parser.add_argument("--all", "-a", action="store_true", help="列举全部（自动分页）")
    parser.add_argument("--json", action="store_true", help="输出原始 JSON（不格式化）")
    args = parser.parse_args()

    platform_url, token = load_config()

    if getattr(args, "all"):
        # 自动分页获取全部
        all_results = []
        page = 1
        while True:
            result = search_knowledge_bases(platform_url, token, keyword=args.keyword, page=page, page_size=50)
            if result.get("code") != 200:
                print(json.dumps(result, ensure_ascii=False))
                sys.exit(1)
            items = result.get("result", [])
            if not items:
                break
            all_results.extend(items)
            total = result.get("total", 0)
            if len(all_results) >= total:
                break
            page += 1

        if args.json:
            print(json.dumps({"code": 200, "total": len(all_results), "result": all_results}, ensure_ascii=False, indent=2))
        else:
            print(f"共 {len(all_results)} 个知识库：\n")
            print(f"{'序号':<6}{'知识库名称':<30}{'描述':<25}{'总字数':<15}{'知识库ID':<55}")
            print("-" * 131)
            for i, kb in enumerate(all_results, 1):
                name = kb.get("knowledge_base_name", "")[:28]
                desc = (kb.get("description") or "")[:23]
                words = kb.get("total_words", "0")
                kb_id = kb.get("knowledge_base_id", "")
                print(f"{i:<6}{name:<30}{desc:<25}{words:<15}{kb_id:<55}")
    else:
        result = search_knowledge_bases(platform_url, token, keyword=args.keyword, page=args.page, page_size=args.page_size)

        if result.get("code") != 200:
            print(json.dumps({"error": result.get("msg", "请求失败")}, ensure_ascii=False))
            sys.exit(1)

        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            items = result.get("result", [])
            total = result.get("total", 0)
            print(f"共 {total} 个知识库（当前第 {args.page} 页，显示 {len(items)} 条）：\n")
            print(f"{'序号':<6}{'知识库名称':<30}{'描述':<25}{'总字数':<15}{'知识库ID':<55}")
            print("-" * 131)
            for i, kb in enumerate(items, 1):
                name = kb.get("knowledge_base_name", "")[:28]
                desc = (kb.get("description") or "")[:23]
                words = kb.get("total_words", "0")
                kb_id = kb.get("knowledge_base_id", "")
                print(f"{i:<6}{name:<30}{desc:<25}{words:<15}{kb_id:<55}")


if __name__ == "__main__":
    main()
