# list_assistants.py：列举小禹AI中台当前用户有访问权限的所有智能体
# -*- coding: utf-8 -*-
"""
list_assistants.py - 列举小禹AI中台当前用户有访问权限的所有智能体

使用方法:
  python list_assistants.py                                          # 默认第1页，每页50条
  python list_assistants.py --page 2 --perpage 20                    # 翻页
  python list_assistants.py --type 0                                 # 只看聊天助手
  python list_assistants.py --type 0 --type 3                        # 多类型筛选（聊天助手+工作流）
  python list_assistants.py --chatable                               # 速记：API 可对话的类型（0/1/3/4）
  python list_assistants.py --all                                    # 自动翻页拉取全部
  python list_assistants.py --json                                   # 输出原始 JSON

输出:
  智能体列表（表格或 JSON）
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


# 智能体类型映射
ASSISTANT_TYPES = {
    0: "聊天助手",
    1: "交互生成类",
    2: "嵌入第三方",
    3: "工作流",
    4: "多智能体",  # 通过问题分类器路由给子智能体的编排型
}

# API 可直接对话的类型（不含 type=2，因为嵌入第三方需要应用本身实现对话）
CHATTABLE_TYPES = [0, 1, 3, 4]


def list_assistants(platform_url, token, page=1, perpage=50, assistant_types=None):
    """列举当前用户有访问权限的所有智能体

    assistant_types: list[int] 或 None。None=不限。
    多值通过 query string 重复参数传递：?assistant_type=0&assistant_type=3
    （服务端用 Go gin，不支持逗号分隔，也不支持 assistant_type[] 数组括号语法）
    """
    qs = [f"page={page}", f"perpage={perpage}"]
    if assistant_types:
        for t in assistant_types:
            qs.append(f"assistant_type={t}")
    path = f"/api/app/at/api/v1/assistants?" + "&".join(qs)
    return api_request(platform_url, token, path, method="GET")


def list_all_assistants(platform_url, token, perpage=50, assistant_types=None):
    """自动翻页拉取全部智能体"""
    all_items = []
    page = 1
    while True:
        result = list_assistants(platform_url, token, page=page, perpage=perpage,
                                  assistant_types=assistant_types)
        if result.get("code") != 200:
            return result, all_items
        items = result.get("result", []) or []
        all_items.extend(items)
        total = result.get("total", 0)
        if len(all_items) >= total or not items:
            break
        page += 1
    return {"code": 200, "total": len(all_items)}, all_items


def format_status(item):
    """生成状态标签"""
    tags = []
    if item.get("published"):
        tags.append("已发布")
    else:
        tags.append("未发布")
    if item.get("public"):
        tags.append("公开")
    if item.get("is_stick") or item.get("fix_top"):
        tags.append("置顶")
    return " ".join(tags)


def format_type(t):
    """智能体类型转可读名"""
    return ASSISTANT_TYPES.get(t, f"type{t}")


def main():
    parser = argparse.ArgumentParser(description="列举小禹AI中台所有可访问的智能体")
    parser.add_argument("--page", "-p", type=int, default=1, help="页码（默认1）")
    parser.add_argument("--perpage", "-P", type=int, default=50, help="每页条数（默认50，文档建议）")
    parser.add_argument("--type", "-t", type=int, action="append",
                        choices=list(ASSISTANT_TYPES.keys()),
                        help="智能体类型筛选，可多次传入。0:聊天助手 1:交互生成类 2:嵌入第三方 3:工作流 4:多智能体。不传=所有类型")
    parser.add_argument("--chatable", "-c", action="store_true",
                        help="等价于 --type 0 --type 1 --type 3 --type 4（API 可直接对话的类型，排除嵌入第三方）")
    parser.add_argument("--all", "-a", action="store_true", help="自动翻页拉取全部")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    # 合并类型筛选
    assistant_types = list(args.type) if args.type else None
    if args.chatable:
        chat_set = set(CHATTABLE_TYPES)
        if assistant_types:
            assistant_types = sorted(chat_set.intersection(set(assistant_types)))
        else:
            assistant_types = list(CHATTABLE_TYPES)

    platform_url, token = load_config()

    if args.all:
        result, items = list_all_assistants(platform_url, token,
                                              perpage=args.perpage,
                                              assistant_types=assistant_types)
        if result.get("code") != 200:
            print(json.dumps({"error": result.get("msg", "请求失败")}, ensure_ascii=False))
            sys.exit(1)
        total = len(items)
        result_out = {"code": 200, "total": total, "result": items}
    else:
        result = list_assistants(platform_url, token,
                                  page=args.page, perpage=args.perpage,
                                  assistant_types=assistant_types)
        if result.get("code") != 200:
            print(json.dumps({"error": result.get("msg", "请求失败")}, ensure_ascii=False))
            sys.exit(1)
        items = result.get("result", []) or []
        total = result.get("total", len(items))

    if args.json:
        out = result if not args.all else result_out
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    # 表头描述
    mode = "全部" if args.all else f"第 {args.page} 页"
    if assistant_types:
        type_label = "/".join(format_type(t) for t in assistant_types)
        header = f"🤖 智能体列表（{mode}，类型：{type_label}，共 {total} 个可访问）"
    else:
        header = f"🤖 智能体列表（{mode}，共 {total} 个可访问）"
    print(header + "\n")

    if not items:
        print("没有符合条件的智能体。")
        return

    print(f"{'序号':<6}{'类型':<10}{'名称':<28}{'创建者':<12}{'状态':<18}{'问题数':<8}{'智能体ID':<38}")
    print("-" * 120)

    for i, item in enumerate(items, 1):
        type_str = format_type(item.get("assistant_type"))
        name = (item.get("assistant_name") or "未命名")[:26]
        creator = (item.get("creator_nickname") or item.get("creator_id") or "-")[:10]
        status = format_status(item)
        qnum = item.get("questions_num", 0)
        aid = item.get("assistant_id", "")
        print(f"{i:<6}{type_str:<10}{name:<28}{creator:<12}{status:<18}{qnum:<8}{aid:<38}")

    # 第二段：详细描述
    print(f"\n📋 智能体简介：\n")
    for i, item in enumerate(items, 1):
        name = item.get("assistant_name") or "未命名"
        desc = (item.get("description") or "（无描述）").strip().replace("\n", " ")
        if len(desc) > 80:
            desc = desc[:78] + "..."
        tags = ", ".join(t.get("name", "") for t in (item.get("tags_info") or []))
        tag_str = f"  [{tags}]" if tags else ""
        type_str = format_type(item.get("assistant_type"))
        # 对不可 API 对话的类型打标记
        warn = "  ⚠️ 此类型 API 不可直接对话" if item.get("assistant_type") == 2 else ""
        print(f"  {i:>2}. [{type_str}] {name}{tag_str}{warn}")
        print(f"      {desc}")

    if not args.all and total > len(items):
        pages = (total + args.perpage - 1) // args.perpage
        print(f"\n💡 还有 {total - len(items)} 个，翻页：--page 2（共 {pages} 页）或 --all 拉全部")


if __name__ == "__main__":
    main()
