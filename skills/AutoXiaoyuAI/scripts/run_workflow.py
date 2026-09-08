# run_workflow.py：执行小禹AI中台的工作流智能体（type=3 工作流模式）
# -*- coding: utf-8 -*-
"""
run_workflow.py - 执行小禹AI中台的工作流智能体（type=3 工作流模式）

不同于 chat_assistant.py（走 /chat 接口，对 type=3 只是兜底问答），
本脚本走 /workflow/{session_id}/run 接口，真正执行底层 Dify 工作流，
返回完整的工作流输出（如 ECharts 可视化、报告等）。

完整链路：
  1. 列举智能体获取 assistant_id → list_assistants.py（找 type=3 的）
  2. 拿详情获取 workflow_id 和 llm_model_id → GET /api/app/at/api/v1/assistant/{id}
  3. 拿工作流表单定义             → GET /api/app/at/api/v1/assistant/workflow/config/{workflow_id}
  4. 拿 user_id                  → GET /api/as/user/getUserInfo
  5. 创建会话                    → POST /api/app/at/api/v1/assistant/session/{user_id}
  6. WS 工作流执行               → wss://.../api/app/at/api/v1/assistant/workflow/{session_id}/run

使用方法:
  # 看看某工作流需要填哪些表单（不实际执行）
  python run_workflow.py --assistant-id <ID> --show-form

  # 填写表单字段并执行（--field 可重复传）
  python run_workflow.py --assistant-id <ID> \\
      --field file_name=测试教材 \\
      --field file_type=活页式/工作手册式教材（如项目化、任务驱动型） \\
      --field input_file=2026041611_baz9thomaiyyy_lv0.pdf

  # 用 JSON 一次性传所有字段（适合自动化）
  python run_workflow.py --assistant-id <ID> \\
      --fields-json '{"file_name":"测试教材","file_type":"活页式...","input_file":["xxx.pdf"]}'

  # question 也可显式指定（不传则由表单自动拼接）
  python run_workflow.py --assistant-id <ID> --fields-json '...' --question "请审阅这份教材"

  # 复用已有 session_id 多次执行
  python run_workflow.py --session-id <ID> --fields-json '...'

  # JSON 输出（含所有帧、统计）
  python run_workflow.py --assistant-id <ID> --fields-json '...' --json

  # 安静模式：只输出最终 answer
  python run_workflow.py --assistant-id <ID> --fields-json '...' --quiet

表单字段值的类型约定：
  - text_input / paragraph:  字符串，直接传
  - select:                  字符串，必须是 options 中之一
  - file_list:               字符串数组，如 ["file1.pdf", "file2.docx"]；
                             单个文件也可传字符串，脚本会自动包成 [value]
  - 其他类型:                 原样传给服务端
"""

import argparse
import json
import sys
import os
import io
import ssl
from urllib.request import Request, urlopen

# Windows 控制台 UTF-8 输出
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_config, api_request  # noqa

# 加载隔离安装的 websocket-client
LIBS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libs")
if LIBS_DIR not in sys.path:
    sys.path.insert(0, LIBS_DIR)

try:
    import websocket  # type: ignore
    from websocket._exceptions import WebSocketException
    HAS_WS = True
except ImportError:
    HAS_WS = False


# =============================================================================
# 1. 拉详情 / 表单 / user_id / 会话
# =============================================================================

def get_assistant_detail(platform_url, token, assistant_id):
    """获取智能体详情，返回 result dict"""
    result = api_request(platform_url, token,
                          f"/api/app/at/api/v1/assistant/{assistant_id}", method="GET")
    if result.get("code") == 200:
        return result.get("result", {}), None
    return None, result.get("msg", "获取详情失败")


def get_workflow_config(platform_url, token, workflow_id):
    """获取工作流表单定义，返回 result dict（含 user_input_form 数组）"""
    result = api_request(platform_url, token,
                          f"/api/app/at/api/v1/assistant/workflow/config/{workflow_id}",
                          method="GET")
    if result.get("code") == 200:
        return result.get("result", {}), None
    return None, result.get("msg", "获取工作流配置失败")


def get_user_id(platform_url, token):
    """从 getUserInfo 拿 user_id"""
    result = api_request(platform_url, token, "/api/as/user/getUserInfo", method="GET")
    if result.get("code") != 200:
        return None, result.get("msg", "getUserInfo 失败")
    return result.get("result", {}).get("id"), None


def create_session(platform_url, token, user_id, assistant_id, name=""):
    """创建会话"""
    body = {"assistant_id": assistant_id}
    if name:
        body["name"] = name
    result = api_request(platform_url, token,
                          f"/api/app/at/api/v1/assistant/session/{user_id}", body=body)
    if result.get("code") != 200:
        return None, result.get("msg", "创建会话失败")
    return result.get("result", {}).get("session_id"), None


# =============================================================================
# 2. 表单解析与拼装
# =============================================================================

def _looks_like_internal_field(field_def):
    """检测是否像"内部字段"（前端会自动注入、用户不需要填）

    判定规则（满足任一即视为内部字段）：
    - label 与 variable 完全相同，且 variable 是 ASCII（如下划线/驼峰命名的底层字段）
    - variable 以常见内部前缀开头：datrix_、sys_、internal_
    """
    var_name = field_def.get("variable", "")
    label = field_def.get("label", "")
    if not var_name:
        return False
    # 常见内部前缀
    internal_prefixes = ("datrix_", "sys_", "internal_", "_")
    if any(var_name.startswith(p) for p in internal_prefixes):
        return True
    # label 与 variable 相同且全 ASCII
    if var_name == label and all(ord(c) < 128 for c in var_name):
        return True
    return False


def parse_user_input_form(config_result):
    """从 workflow/config 的 result 里解析出表单字段列表

    返回: list[dict]，每项形如：
        {
          "type": "text-input" / "select" / "file-list" / "paragraph" / ...,
          "variable": "file_name",
          "label": "教材名称",
          "required": True,
          "options": [...],            # select 才有
          "max_length": 256,
          "allowed_file_types": [...], # file-list 才有
          "internal": False,           # 是否为前端注入的内部字段（校验时可跳过）
        }
    """
    raw = config_result.get("user_input_form", []) or []
    parsed = []
    for item in raw:
        if not isinstance(item, dict) or len(item) != 1:
            continue
        # item 形如 {"text_input": {...}} / {"select": {...}} / {"file_list": {...}}
        fkey, fdef = next(iter(item.items()))
        if not isinstance(fdef, dict):
            continue
        field = {
            "type": fdef.get("type", fkey.replace("_", "-")),
            "variable": fdef.get("variable", ""),
            "label": fdef.get("label", ""),
            "required": bool(fdef.get("required", False)),
            "options": fdef.get("options", []),
            "max_length": fdef.get("max_length"),
            "allowed_file_types": fdef.get("allowed_file_types", []),
            "allowed_file_extensions": fdef.get("allowed_file_extensions", []),
        }
        field["internal"] = _looks_like_internal_field(field)
        parsed.append(field)
    return parsed


def coerce_field_value(field_def, raw_value):
    """根据字段类型把命令行字符串值转成合适的 JSON 类型

    - file-list:  逗号分隔 → 数组；单值也包成数组
    - 其他:        原样字符串
    """
    ftype = field_def["type"]
    if ftype == "file-list":
        # 支持：--field input_file=a.pdf  或 --field input_file=a.pdf,b.docx
        if isinstance(raw_value, list):
            return raw_value
        if not raw_value:
            return []
        # 逗号分隔（注意：文件名理论上可能含逗号，但极少见；可用 --fields-json 处理特殊情况）
        parts = [p.strip() for p in str(raw_value).split(",") if p.strip()]
        return parts
    return raw_value


def build_input_array(form_fields, user_values):
    """把用户填写的 values 拼成服务端期望的 input[] 数组

    input[] 每项: {"type": "text-input"/"select"/..., "key": "file_name",
                   "key_name": "教材名称", "value": ...}
    """
    result = []
    for field in form_fields:
        var_name = field["variable"]
        if var_name not in user_values:
            continue
        raw = user_values[var_name]
        value = coerce_field_value(field, raw)
        result.append({
            "type": field["type"],
            "key": var_name,
            "key_name": field["label"],
            "value": value,
        })
    return result


def validate_required_fields(form_fields, user_values, skip_internal=True):
    """校验必填字段是否都填了；返回缺失字段列表

    skip_internal=True 时，自动跳过"内部字段"（前端会注入的 datrix_* 之类），
    因为这些字段虽然 config 声明 required，但服务端实际不严格校验，前端会自动注入。
    """
    missing = []
    for field in form_fields:
        if not field["required"]:
            continue
        if skip_internal and field.get("internal"):
            continue
        if field["variable"] not in user_values:
            missing.append(field)
            continue
        val = user_values[field["variable"]]
        if val in (None, "", []):
            missing.append(field)
    return missing


def validate_select_fields(form_fields, user_values):
    """校验 select 字段值是否在 options 内；返回警告列表"""
    warnings = []
    for field in form_fields:
        if field["type"] != "select":
            continue
        var_name = field["variable"]
        if var_name not in user_values:
            continue
        val = user_values[var_name]
        if field["options"] and val not in field["options"]:
            warnings.append(
                f"字段 {var_name} 的值 '{val[:40]}' 不在 options 内。可选: {field['options']}"
            )
    return warnings


# =============================================================================
# 3. WS 工作流执行
# =============================================================================

def build_ws_url(platform_url, token, session_id, user_id):
    """构造工作流模式 WS URL"""
    host_port = platform_url.replace("https://", "").replace("http://", "").rstrip("/")
    ws_scheme = "wss" if platform_url.startswith("https") else "ws"
    return (f"{ws_scheme}://{host_port}"
            f"/api/app/at/api/v1/assistant/workflow/{session_id}/run"
            f"?access-token={token}&user_id={user_id}")


def run_workflow_via_ws(platform_url, token, user_id, session_id,
                        input_array, question=None, llm_model_id="",
                        related_session_ids=None,
                        on_chunk=None, raw_frames=None, timeout=600):
    """通过 WS 执行工作流

    与聊天模式（chat_assistant.py）的协议**完全不同**：
    - URL 是 /workflow/{session_id}/run，带 user_id query
    - body 含 input[] 数组（来自 config.user_input_form）
    - 帧数通常远多于聊天模式（实测 1400~2100 帧 vs 聊天几百帧）
    - **answer 协议是增量式（token 流），不是聊天模式的累积式**：
        * 前面 status=1 的帧：answer 是 JSON 编码的单个 token（需 json.loads 解码）
        * 倒数第 2 帧（status=1，长度大）：是 token 流的合并快照，已包含在累积里，跳过避免重复
        * 最后一帧（status=2，answer=""）：结束信号
    - steps 数组通常为空（工作流不暴露内部步骤）

    真正的完整答案 = 把所有 status=1 帧的 answer 解码后拼接

    返回: dict {answer, message_id, source, steps, status, frames_count, ...}
    """
    if not HAS_WS:
        raise RuntimeError("缺少 websocket-client 依赖。请重新安装："
                           "pip install --target scripts/libs websocket-client")

    ws_url = build_ws_url(platform_url, token, session_id, user_id)

    # 拼默认 question：根据 input 推导（如 "教材名称: 测试教材；教材类型: 活页式...；..."）
    if question is None:
        parts = []
        for item in input_array:
            v = item.get("value")
            if isinstance(v, list):
                v = ", ".join(str(x) for x in v)
            if v:
                parts.append(f"{item.get('key_name', item.get('key'))}: {v}")
        question = "；".join(parts)

    msg = {
        "session_id": session_id,
        "question": question,
        "history": [],
        "knowledge_base_files": [],
        "knowledge_bases": [],
        "knowledge_base_only": False,
        "flag": 0,
        "file_ids": [],
        "logfilesList": [],
        "file_qa_active": False,
        "prompt_id": 0,
        "llm_model_id": llm_model_id or "",
        "related_session_ids": related_session_ids or [],
        "input": input_array,
        "workflow_id": 0,
    }

    ctx_ssl = {"cert_reqs": ssl.CERT_NONE}
    try:
        ws = websocket.create_connection(ws_url, timeout=timeout, sslopt=ctx_ssl)
    except Exception as e:
        # WS 升级失败（如服务端校验 input 表单后拒绝升级，返回 400）
        msg_str = str(e)
        # 提取服务端返回的 JSON 错误信息
        if "{" in msg_str and "}" in msg_str:
            try:
                start = msg_str.index("{")
                end = msg_str.rindex("}") + 1
                err_json = json.loads(msg_str[start:end])
                raise RuntimeError(
                    f"工作流执行被服务端拒绝: {err_json.get('message', err_json.get('code', msg_str))}"
                )
            except json.JSONDecodeError:
                pass
        raise RuntimeError(f"WS 连接失败: {msg_str}")
    ws.send(json.dumps(msg, ensure_ascii=False))

    answer = ""
    message_id = ""
    source = []
    final_steps = []
    status = 0
    answer_at = ""
    create_at = ""
    frame_count = 0
    # 工作流模式 answer 协议（与聊天模式完全不同！）：
    #   - 前面 status=1 的帧：answer 是单个 token（被 JSON 字符串编码过，需 json.loads 解码）
    #   - 倒数第 2 帧（status=1，较大）：token 流的合并快照（不一定每帧都有，可忽略）
    #   - 最后一帧（status=2，answer=""）：结束信号
    # 真正的完整答案 = 把所有 status=1 帧的 answer 解码后拼接
    tokens_collected = []  # 累积所有 token（已 JSON 解码）

    try:
        while True:
            try:
                raw = ws.recv()
            except WebSocketException:
                break
            except Exception:
                # 网络/超时也视为结束
                break
            if not raw:
                break

            frame_count += 1
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            if raw_frames is not None:
                raw_frames.append(data)

            if not isinstance(data, dict):
                continue

            cur_status = data.get("status", 0)
            cur_answer_raw = data.get("answer", "")

            if cur_answer_raw:
                if cur_status == 3:
                    # 错误帧：answer 是完整的错误信息字符串（没被 JSON 编码），直接保存供错误处理用
                    answer = cur_answer_raw
                elif cur_status == 1:
                    # 增量式 token 流：每帧 answer 是 JSON 编码的单个 token（或合并片段）
                    # 需要先 json.loads 解码出真实文本
                    try:
                        token_text = json.loads(cur_answer_raw) if isinstance(cur_answer_raw, str) else cur_answer_raw
                    except (json.JSONDecodeError, TypeError):
                        # 解码失败时退化为直接用原始字符串
                        token_text = cur_answer_raw

                    # 防御：如果当前"token"已经是 answer 的超长前缀（说明平台改回累积式了），
                    # 我们仍然能用拼接逻辑处理
                    if isinstance(token_text, str):
                        # 检测是否是"整包快照帧"（倒数第 2 帧）：长度远大于一般 token
                        # 一般 token 是 3-6 字，整包是几百字
                        # 但更可靠的判据是：这一帧内容是否是已累积 answer 的"开头"
                        # 如果是，说明它是重新发送的快照（不是新 token），跳过避免重复
                        if (len(token_text) > 50 and answer
                                and token_text.startswith(answer[:min(50, len(answer))])):
                            # 整包快照帧，跳过（answer 已经包含这些内容）
                            pass
                        else:
                            tokens_collected.append(token_text)
                            answer += token_text  # 累积成完整答案
                            if on_chunk:
                                on_chunk(token_text)  # 流式打印本次 delta
                # status=2 时 answer 通常是空字符串，不处理

            if data.get("message_id"):
                message_id = data["message_id"]
            if data.get("source"):
                source = data["source"]
            if data.get("steps"):
                final_steps = data["steps"]
            if data.get("answer_at"):
                answer_at = data["answer_at"]
            if data.get("create_at"):
                create_at = data["create_at"]
            status = cur_status or status
    finally:
        try:
            ws.close()
        except Exception:
            pass

    # answer 已经在循环里累积完毕（完整结果）

    return {
        "answer": answer,
        "message_id": message_id,
        "source": source,
        "steps": final_steps,
        "status": status,
        "answer_at": answer_at,
        "create_at": create_at,
        "frames_count": frame_count,
        "question_sent": question,
    }


def split_answer_sections(answer):
    """从完整 answer（Markdown 文本）里拆出 text 和 echarts 等代码块

    工作流智能体返回的 answer 通常是：
        # 报告标题
        <Markdown 报告内容>
        ```echarts
        { ... ECharts 配置 ... }
        ```

    本函数把它拆成：
        {"text": "<Markdown 文本（去掉 echarts 代码块）>",
         "echarts": ["<ECharts 配置 1>", "<ECharts 配置 2>", ...]}

    跟前端展示逻辑一致，便于 LLM 后续处理或保存到文件。
    """
    import re
    if not answer:
        return {"text": "", "echarts": []}

    echarts_blocks = []
    text_parts = []
    last_end = 0

    # 匹配 ```echarts ... ``` 代码块
    pattern = re.compile(r"```echarts\s*\n(.*?)\n```", re.DOTALL)
    for m in pattern.finditer(answer):
        # 代码块之前的文本
        text_parts.append(answer[last_end:m.start()])
        echarts_blocks.append(m.group(1).strip())
        last_end = m.end()
    text_parts.append(answer[last_end:])  # 末尾剩余

    text = "".join(text_parts).rstrip()
    return {"text": text, "echarts": echarts_blocks}


# =============================================================================
# 4. CLI 输出辅助
# =============================================================================

def print_form_summary(form_fields, detail):
    """打印表单字段一览（--show-form 用）"""
    print(f"\n📋 工作流智能体: {detail.get('assistant_name', '')}")
    print(f"   assistant_id: {detail.get('assistant_id', '')}")
    print(f"   workflow_id:  {detail.get('workflow_id', '')}")
    print(f"   llm_model_id: {detail.get('llm_model_id', '')}")
    print()
    print(f"📝 表单字段（共 {len(form_fields)} 项）:\n")
    for i, field in enumerate(form_fields, 1):
        tags = []
        if field["required"]:
            tags.append("✅必填")
        else:
            tags.append("可选")
        if field.get("internal"):
            tags.append("🔒内部（前端注入，可跳过）")
        req = " ".join(tags)
        print(f"  [{i}] {field['variable']}  ({field['label']})")
        print(f"      类型: {field['type']}   {req}")
        if field["max_length"]:
            print(f"      最大长度: {field['max_length']}")
        if field["options"]:
            print(f"      可选值:")
            for opt in field["options"]:
                print(f"        - {opt}")
        if field["allowed_file_types"]:
            print(f"      允许的文件类型: {field['allowed_file_types']}")
        if field["allowed_file_extensions"]:
            print(f"      允许的扩展名: {field['allowed_file_extensions']}")
        print()


def parse_kv_pair(s):
    """解析 'key=value' 形式的字符串，value 部分原样保留（包括 = 号之后的所有内容）"""
    if "=" not in s:
        raise argparse.ArgumentTypeError(
            f"参数 '{s}' 格式错误，应为 key=value 形式"
        )
    k, v = s.split("=", 1)
    return k.strip(), v


def main():
    parser = argparse.ArgumentParser(
        description="执行小禹AI中台的工作流智能体（type=3 工作流模式，真正执行 Dify 工作流）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("使用方法:", 1)[1] if "使用方法:" in __doc__ else "",
    )

    # 目标会话/智能体（二选一）
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--assistant-id", "-a", help="智能体ID（自动创建新会话）")
    target_group.add_argument("--session-id", "-s", help="已有会话ID（多轮执行复用）")

    # 表单填写（两种方式）
    parser.add_argument("--field", "-F", action="append", default=[],
                        type=parse_kv_pair,
                        metavar="KEY=VALUE",
                        help="表单字段值，可重复传。如 --field file_name=测试教材。"
                             "file-list 类型可用逗号分隔多文件：--field input_file=a.pdf,b.docx")
    parser.add_argument("--fields-json",
                        help="用 JSON 对象一次性传所有字段，"
                             "如 --fields-json '{\"file_name\":\"测试教材\",\"input_file\":[\"a.pdf\"]}'")

    parser.add_argument("--question", "-q",
                        help="问题文本。不传则自动从表单值拼接（'字段名: 值；字段名: 值'）")
    parser.add_argument("--name", "-n", default="",
                        help="会话标题（仅在 --assistant-id 创建新会话时生效）")

    # 调试 / 查看
    parser.add_argument("--show-form", action="store_true",
                        help="只显示该工作流的表单字段定义，不执行")
    parser.add_argument("--strict-required", action="store_true",
                        help="严格校验所有必填字段（默认跳过 datrix_* 等前端注入的内部字段）")

    # 高级
    parser.add_argument("--related-session-ids", nargs="+",
                        help="相关会话 ID 列表（被多智能体路由到本工作流时传父会话 ID）")

    # 行为控制
    parser.add_argument("--no-stream", action="store_true", help="不流式打印，等完整结果")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    parser.add_argument("--quiet", action="store_true", help="只输出 answer 本身（stdout）")
    parser.add_argument("--split-sections", action="store_true",
                        help="JSON 输出时把 answer 按 Markdown 代码块拆分成 text + echarts 等"
                             "（便于后续解析）")

    args = parser.parse_args()

    if not HAS_WS and not args.show_form:
        print("❌ 缺少依赖 websocket-client。请运行：", file=sys.stderr)
        print("   pip install --target scripts/libs websocket-client", file=sys.stderr)
        sys.exit(2)

    platform_url, token = load_config()

    # --- 拉详情（含 workflow_id 和 llm_model_id） ---
    detail, err = get_assistant_detail(platform_url, token, args.assistant_id if args.assistant_id else None)
    # 如果只有 session-id，也要拉详情：先得拿 assistant_id
    if args.session_id and (err or not detail):
        # session-id 模式下无法直接知道 assistant_id；让用户也传 --assistant-id 或
        # 我们尝试从 session 拿（如果有该接口）；这里直接报错给清晰提示
        if not args.assistant_id:
            print("❌ --session-id 模式下也需要同时传 --assistant-id 用于拉工作流配置",
                  file=sys.stderr)
            sys.exit(1)

    if err or not detail:
        print(f"❌ 获取智能体详情失败: {err}", file=sys.stderr)
        sys.exit(1)

    workflow_id = detail.get("workflow_id")
    llm_model_id = detail.get("llm_model_id", "")
    assistant_id = args.assistant_id or detail.get("assistant_id")

    if not workflow_id:
        print(f"❌ 该智能体没有关联 workflow_id，可能不是 type=3 工作流智能体。", file=sys.stderr)
        print(f"   assistant_type={detail.get('assistant_type')}", file=sys.stderr)
        print(f"   请用 chat_assistant.py 走聊天模式。", file=sys.stderr)
        sys.exit(1)

    # --- 拉工作流表单 ---
    cfg, err = get_workflow_config(platform_url, token, workflow_id)
    if err or not cfg:
        print(f"❌ 获取工作流 {workflow_id} 配置失败: {err}", file=sys.stderr)
        sys.exit(1)

    form_fields = parse_user_input_form(cfg)

    # --- 只看表单 ---
    if args.show_form:
        print_form_summary(form_fields, detail)
        return

    # --- 合并表单值（--fields-json 优先，--field 补充） ---
    user_values = {}
    if args.fields_json:
        try:
            user_values = json.loads(args.fields_json)
            if not isinstance(user_values, dict):
                raise ValueError("fields-json 必须是 JSON 对象")
        except Exception as e:
            print(f"❌ --fields-json 解析失败: {e}", file=sys.stderr)
            sys.exit(1)

    for k, v in args.field:
        user_values[k] = v

    # --- 校验 ---
    skip_internal = not args.strict_required
    missing = validate_required_fields(form_fields, user_values, skip_internal=skip_internal)
    if missing:
        print(f"\n❌ 以下必填字段未填写:\n", file=sys.stderr)
        for f in missing:
            print(f"   - {f['variable']} ({f['label']})", file=sys.stderr)
        print(f"\n💡 查看完整表单: --assistant-id {assistant_id} --show-form", file=sys.stderr)
        sys.exit(1)

    warnings = validate_select_fields(form_fields, user_values)
    if warnings:
        print(f"⚠️ select 字段值校验警告:\n", file=sys.stderr)
        for w in warnings:
            print(f"   - {w}", file=sys.stderr)
        print()

    # --- 构造 input[] 数组 ---
    input_array = build_input_array(form_fields, user_values)
    if not input_array:
        print(f"❌ 没有任何输入字段，请检查 --field 或 --fields-json", file=sys.stderr)
        sys.exit(1)

    # --- 拿 user_id + 创建会话（如果走 --assistant-id） ---
    if args.session_id:
        session_id = args.session_id
        user_id_obj, _ = get_user_id(platform_url, token)
        user_id = user_id_obj or "admin"
    else:
        user_id, err = get_user_id(platform_url, token)
        if not user_id:
            print(f"❌ 获取 user_id 失败: {err}", file=sys.stderr)
            sys.exit(1)
        session_id, err = create_session(
            platform_url, token, user_id, assistant_id,
            name=args.name or detail.get("assistant_name", "")
        )
        if not session_id:
            print(f"❌ 创建会话失败: {err}", file=sys.stderr)
            sys.exit(1)
        if not args.quiet and not args.json:
            print(f"✅ 已创建会话: {session_id}  (下次复用: --session-id {session_id})\n",
                  file=sys.stderr)

    # --- 执行 ---
    raw_frames_all = [] if args.json else None

    def on_chunk(delta):
        if not args.no_stream and not args.json and not args.quiet:
            sys.stdout.write(delta)
            sys.stdout.flush()

    if not args.quiet and not args.json:
        print(f"🚀 开始执行工作流（workflow_id={workflow_id}, {len(input_array)} 个表单字段）...",
              file=sys.stderr)
        if not args.no_stream:
            print(f"   流式输出:\n", file=sys.stderr)

    try:
        result = run_workflow_via_ws(
            platform_url, token, user_id, session_id,
            input_array=input_array,
            question=args.question,
            llm_model_id=llm_model_id,
            related_session_ids=args.related_session_ids,
            on_chunk=on_chunk,
            raw_frames=raw_frames_all,
            timeout=600,  # 工作流执行可能较长
        )
    except Exception as e:
        print(f"\n❌ 工作流执行失败: {e}", file=sys.stderr)
        sys.exit(1)

    # 服务端会以 status=3 表示工作流执行错误，answer 字段是错误信息（含原始 JSON）
    if result["status"] == 3:
        err_msg = result["answer"]
        # 尝试解析出 message 字段
        if "{" in err_msg and '"message"' in err_msg:
            try:
                start = err_msg.index("{")
                end = err_msg.rindex("}") + 1
                err_json = json.loads(err_msg[start:end])
                err_msg = err_json.get("message", err_msg)
            except json.JSONDecodeError:
                pass
        # 已经流式打印过的部分回退一行
        if not args.no_stream and not args.json and not args.quiet:
            sys.stdout.write("\r" + " " * 80 + "\r")
            sys.stdout.flush()
        print(f"❌ 服务端返回错误: {err_msg}", file=sys.stderr)
        if args.json:
            out = {
                "session_id": session_id,
                "assistant_id": assistant_id,
                "workflow_id": workflow_id,
                "input": input_array,
                "error": result["answer"],
                "frames_count": result["frames_count"],
                "raw_frames": raw_frames_all,
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(1)

    if not args.no_stream and not args.json and not args.quiet:
        sys.stdout.write("\n")
        sys.stdout.flush()

    # --- 输出 ---
    if args.json:
        out = {
            "session_id": session_id,
            "assistant_id": assistant_id,
            "workflow_id": workflow_id,
            "user_id": user_id,
            "input": input_array,
            "question_sent": result["question_sent"],
            "answer": result["answer"],
            "source": result["source"],
            "steps": result["steps"],
            "message_id": result["message_id"],
            "status": result["status"],
            "answer_at": result["answer_at"],
            "create_at": result["create_at"],
            "frames_count": result["frames_count"],
            "raw_frames": raw_frames_all,
        }
        if args.split_sections:
            out["sections"] = split_answer_sections(result["answer"])
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    if args.quiet:
        print(result["answer"])
        return

    # 友好输出
    if result["source"]:
        print(f"\n📚 答案来源:", file=sys.stderr)
        for i, src in enumerate(result["source"][:5], 1):
            if isinstance(src, dict):
                print(f"  {i}. {src.get('file_name') or src.get('name') or src}",
                      file=sys.stderr)
            else:
                print(f"  {i}. {src}", file=sys.stderr)

    print(f"\n📊 统计: {result['frames_count']} 帧"
          f", message_id={result['message_id']}"
          f", status={result['status']}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
