# search_content.py：基于语义在小禹AI中台知识库中查找文件内容片段
# -*- coding: utf-8 -*-
"""
search_content.py - 基于语义在小禹AI中台知识库中查找文件内容片段

使用方法:
  python search_content.py --query "智能体访问方式"                     # 默认混合检索+重排序，搜全部知识库
  python search_content.py --query "智能体访问方式" --kb-id <知识库ID>   # 限定知识库
  python search_content.py --query "发票" --search-type 3              # 关键词检索
  python search_content.py --query "报告" --search-type 2              # 向量检索
  python search_content.py --query "发票" --kb-id <ID1> <ID2>          # 多知识库搜索
  python search_content.py --query "发票" --top-n 10                   # 返回10个内容片段
  python search_content.py --query "发票" --score-threshold 0.5        # 分数阈值过滤
  python search_content.py --query "发票" --no-rerank                  # 关闭重排序
  python search_content.py --query "发票" --file-id <文件ID> --kb-id <ID>  # 限定某个文件
  python search_content.py --query "发票" --json                       # 输出原始 JSON

输出:
  匹配的文件内容片段列表（含来源文件、分数、内容）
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
from common import load_config, api_request


SEARCH_TYPE_LABELS = {
    0: "默认",
    1: "混合检索",
    2: "向量检索",
    3: "关键词检索",
}


def search_content(platform_url, token, query, knowledge_bases, top_n=5,
                   score_threshold=0, search_type=1, fulltext_ratio=0.5,
                   rerank=True, rerank_model_id="default_model_id_reranker",
                   file_ids=None):
    """基于语义在知识库中查找文件内容片段"""
    path = "/api/app/at/api/v1/llm/file-phase:search"

    body = {
        "query": query,
        "top_n": top_n,
        "knowledge_bases": knowledge_bases,
        "score_threshold": score_threshold,
        "search_type": search_type,
        "fulltext_ratio": fulltext_ratio,
    }

    # 启用重排序（默认开启）
    if rerank:
        body["rerank_model_id"] = rerank_model_id

    # 限定文件
    if file_ids:
        body["files"] = file_ids

    return api_request(platform_url, token, path, body)


def main():
    parser = argparse.ArgumentParser(description="基于语义在小禹AI中台知识库中查找文件内容片段")
    parser.add_argument("--query", "-q", required=True, help="搜索查询（自然语言）")
    parser.add_argument("--kb-id", "-K", nargs="+",
                        help="知识库ID（可多个）。不传时自动搜索所有可见知识库")
    parser.add_argument("--top-n", "-n", type=int, default=5,
                        help="返回内容片段数（默认5）")
    parser.add_argument("--score-threshold", type=float, default=0.5,
                        help="分数阈值 [0,1)，低于此值的结果被过滤（默认0.5）")
    parser.add_argument("--search-type", "-t", type=int, default=1,
                        choices=[0, 1, 2, 3],
                        help="检索类型：0默认 1混合检索(默认) 2向量检索 3关键词检索")
    parser.add_argument("--fulltext-ratio", type=float, default=0.5,
                        help="混合检索时全文检索占比（默认0.5）")
    parser.add_argument("--no-rerank", action="store_true",
                        help="关闭重排序（默认开启）")
    parser.add_argument("--rerank-model-id", default="default_model_id_reranker",
                        help="重排序模型ID（默认 default_model_id_reranker）")
    parser.add_argument("--file-id", "-f", nargs="+",
                        help="限定搜索的文件ID（需同时指定 --kb-id）")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    platform_url, token = load_config()

    # 如果没传知识库ID，自动获取所有可见知识库
    kb_ids = args.kb_id
    if not kb_ids:
        # 直接调 API 获取知识库列表，避免 import 其他脚本导致 stdout 冲突
        kb_result = api_request(platform_url, token, "/api/app/at/api/v1/knowledge-bases:search", {
            "list_my": True, "page": 1, "page_size": 100
        })
        if kb_result.get("code") != 200:
            sys.stderr.write(json.dumps({"error": f"获取知识库列表失败: {kb_result.get('msg', '未知错误')}"}, ensure_ascii=False) + "\n")
            sys.exit(1)
        kb_ids = [kb["knowledge_base_id"] for kb in kb_result.get("result", [])]
        if not kb_ids:
            sys.stderr.write("未找到任何可见知识库，请通过 --kb-id 指定。\n")
            sys.exit(1)

    # 默认开启重排序，传 --no-rerank 时关闭
    use_rerank = not args.no_rerank

    result = search_content(
        platform_url, token,
        query=args.query,
        knowledge_bases=kb_ids,
        top_n=args.top_n,
        score_threshold=args.score_threshold,
        search_type=args.search_type,
        fulltext_ratio=args.fulltext_ratio,
        rerank=use_rerank,
        rerank_model_id=args.rerank_model_id,
        file_ids=args.file_id,
    )

    if result.get("code") != 200:
        print(json.dumps({"error": result.get("msg", "请求失败")}, ensure_ascii=False))
        sys.exit(1)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    items = result.get("result", [])
    total = result.get("total", 0)
    type_label = SEARCH_TYPE_LABELS.get(args.search_type, "默认")
    rerank_label = " + 重排序" if use_rerank else ""

    print(f"🔍 语义搜索: \"{args.query}\" ({type_label}{rerank_label})")
    print(f"📊 共 {total} 个匹配内容片段\n")

    if not items:
        print("没有找到匹配的内容。")
        print("💡 提示：尝试换 search_type（--search-type 2向量 / 3关键词），或确认知识库已建立索引。")
        return

    for i, item in enumerate(items, 1):
        score = item.get("score", 0)
        file_name = item.get("file_name", "未知")
        content = item.get("content", "")
        words = item.get("words", 0)
        file_id = item.get("file_id", "")
        kb_id = item.get("knowledge_base_id", "")

        print(f"── 内容片段 {i} ──────────────────────────────")
        print(f"📄 文件: {file_name}")
        print(f"🔗 文件ID: {file_id}")
        print(f"📊 分数: {score:.4f} | 字数: {words}")
        if kb_id:
            print(f"📚 知识库: {kb_id}")
        print(f"\n{content}\n")


if __name__ == "__main__":
    main()
