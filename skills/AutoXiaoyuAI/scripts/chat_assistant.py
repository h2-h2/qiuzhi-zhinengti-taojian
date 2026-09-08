# chat_assistant.py：与小禹AI中台智能体对话（支持类型 0/1/3/4）
# -*- coding: utf-8 -*-
"""
chat_assistant.py - 与小禹AI中台智能体对话（支持类型 0/1/3/4）

完整链路：
  1. (可选) 列举智能体获取 assistant_id → list_assistants.py
  2. 拿 user_id                  → GET /api/as/user/getUserInfo
  3. (可选) 创建会话              → POST /api/app/at/api/v1/assistant/session/{user_id}
  4. WS 对话                     → wss://.../api/app/at/api/v1/assistant/{session_id}/chat

使用方法:
  # 最简：一次性问答（自动建会话，用完即抛）
  python chat_assistant.py --assistant-id <ID> --question "你好"

  # 复用会话（手动管理，多轮对话）
  python chat_assistant.py --assistant-id <ID> --create-session --name "财务咨询"
  # → 输出 session_id，下次接着用：
  python chat_assistant.py --session-id <ID> --question "第二个问题"

  # 仅从指定知识库回答
  python chat_assistant.py --assistant-id <ID> --question "报销流程" \\
      --knowledge-base-id <KB_ID> --knowledge-base-only

  # 流式打印（默认） vs 一次性输出
  python chat_assistant.py --assistant-id <ID> --question "..." --no-stream

  # 输出原始 JSON 帧
  python chat_assistant.py --assistant-id <ID> --question "..." --json

  # 中断响应（flag=1，立即断开）
  python chat_assistant.py --session-id <ID> --question "..." --abort

支持类型:
  - 0 聊天助手: ✅ 直接对话
  - 1 交互生成类: ✅ 直接对话正常；但被 type=4 多智能体路由时，服务端不自动转发，需要手动接力（见下）
  - 3 工作流: ✅ 直接对话正常；但被 type=4 多智能体路由时，服务端不自动转发，需要手动接力（见下）
  - 4 多智能体: ✅ 直接对话，服务端根据子智能体类型自动决定是否中转
  - 2 嵌入第三方: ❌ 不支持，需要第三方应用本身实现

关于 type=4 多智能体路由:
  - 子智能体是 type=0/4 时: 服务端自动中转，在当前 WS 连接返回完整答案（对客户端透明）
  - 子智能体是 type=1/3 时: 服务端只返回路由提示 + next_assistant_id，
    需要客户端手动接力（本脚本默认通过 --auto-route 自动完成，可 --no-auto-route 关闭）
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
# 1. user_id 获取
# =============================================================================

def get_user_id(platform_url, token):
    """从 getUserInfo 拿 user_id"""
    result = api_request(platform_url, token, "/api/as/user/getUserInfo", method="GET")
    if result.get("code") != 200:
        return None, result.get("msg", "getUserInfo 失败")
    return result.get("result", {}).get("id"), None


# =============================================================================
# 2. 创建会话
# =============================================================================

def create_session(platform_url, token, user_id, assistant_id,
                   name="", knowledge_base_id="", file_id=""):
    """创建会话，返回 session_id"""
    body = {"assistant_id": assistant_id}
    if name:
        body["name"] = name
    if knowledge_base_id:
        body["knowledge_base_id"] = knowledge_base_id
    if file_id:
        body["file_id"] = file_id
    result = api_request(platform_url, token,
                          f"/api/app/at/api/v1/assistant/session/{user_id}", body=body)
    if result.get("code") != 200:
        return None, result.get("msg", "创建会话失败")
    return result.get("result", {}).get("session_id"), None


# =============================================================================
# 3. WS 对话
# =============================================================================

def build_ws_url(platform_url, token, session_id):
    """根据 HTTP platform_url 推导 WS URL"""
    host_port = platform_url.replace("https://", "").replace("http://", "").rstrip("/")
    ws_scheme = "wss" if platform_url.startswith("https") else "ws"
    return f"{ws_scheme}://{host_port}/api/app/at/api/v1/assistant/{session_id}/chat?access-token={token}"


def chat_via_ws(platform_url, token, session_id, question,
                history=None, knowledge_bases=None, knowledge_base_only=False,
                prompt_id=None, related_session_ids=None, flag=0,
                on_chunk=None, on_step=None, raw_frames=None, timeout=120):
    """通过 WS 发起对话

    协议说明：每帧 answer 字段是**完整答案的累积**（越来越长，新的包含旧的），
    不是增量。所以最终答案 = 最后一帧的 answer。
    流式打印时，delta = 当前帧 answer - 上一帧 answer。

    on_chunk(answer_delta): 每收到一帧 answer 增量时回调（流式打印用）
    on_step(steps): 每帧 steps 数组变化时回调（展示执行进度用）
    raw_frames: list，传入后会append 所有原始帧

    返回: dict {answer, history, source, steps, message_id, questions, status, frames_count}
    """
    if not HAS_WS:
        raise RuntimeError("缺少 websocket-client 依赖。请重新安装："
                           "pip install --target scripts/libs websocket-client")

    ws_url = build_ws_url(platform_url, token, session_id)
    msg = {
        "question": question,
        "history": history or [],
        "knowledge_bases": knowledge_bases or [],
        "knowledge_base_only": knowledge_base_only,
        "flag": flag,
    }
    if prompt_id is not None:
        msg["prompt_id"] = prompt_id
    if related_session_ids:
        msg["related_session_ids"] = related_session_ids

    ctx_ssl = {"cert_reqs": ssl.CERT_NONE}
    ws = websocket.create_connection(ws_url, timeout=timeout, sslopt=ctx_ssl)
    ws.send(json.dumps(msg, ensure_ascii=False))

    answer = ""  # 累积答案（取最后一帧）
    final_history = history or []
    source = []
    final_steps = []
    message_id = ""
    questions = []
    status = 0
    model_amount = None
    next_assistant_id = ""
    frame_count = 0
    last_step_ids = set()
    prev_answer_len = 0  # 上一帧 answer 长度（用于算 delta）

    try:
        while True:
            try:
                raw = ws.recv()
            except WebSocketException:
                # 连接关闭（正常结束）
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

            # answer 是累积式：每帧都是完整答案。取最后一帧即可。
            cur_answer = data.get("answer", "")
            if cur_answer:
                answer = cur_answer
                # 算 delta：当前帧比上一帧多了什么
                if len(cur_answer) > prev_answer_len and on_chunk:
                    delta = cur_answer[prev_answer_len:]
                    on_chunk(delta)
                prev_answer_len = len(cur_answer)

            # 步骤进度
            cur_steps = data.get("steps", [])
            if cur_steps:
                final_steps = cur_steps
                cur_ids = {(s.get("id") or "", s.get("status") or "") for s in cur_steps}
                if cur_ids != last_step_ids and on_step:
                    on_step(cur_steps)
                last_step_ids = cur_ids

            if data.get("history"):
                final_history = data.get("history")
            if data.get("source"):
                source = data.get("source")
            if data.get("message_id"):
                message_id = data.get("message_id")
            if data.get("questions"):
                questions = data.get("questions")
            status = data.get("status", status)
            model_amount = data.get("model_amount", model_amount)
            next_assistant_id = data.get("next_assistant_id", next_assistant_id)
    finally:
        try:
            ws.close()
        except Exception:
            pass

    return {
        "answer": answer,
        "history": final_history,
        "source": source,
        "steps": final_steps,
        "message_id": message_id,
        "questions": questions,
        "status": status,
        "model_amount": model_amount,
        "next_assistant_id": next_assistant_id,
        "frames_count": frame_count,
    }


# =============================================================================
# 4. CLI 输出辅助
# =============================================================================

def print_step_progress(steps):
    """单行刷新步骤进度"""
    def fmt_result(r):
        if not r:
            return ""
        if isinstance(r, dict):
            # 意图识别之类的结果，提取关键字段
            tgt = r.get("target_assistant_name") or r.get("target_assistant_id")
            return f" → {tgt}" if tgt else json.dumps(r, ensure_ascii=False)[:40]
        return f": {r}"

    line = " | ".join(
        f"{s.get('name', s.get('id', '?'))}"
        f"[{s.get('status', '?')}"
        f"{fmt_result(s.get('result'))}]"
        for s in steps
    )
    # \r 单行刷新，限制长度
    sys.stdout.write(f"\r🔄 {line[:100]}")
    sys.stdout.flush()


def get_assistant_detail(platform_url, token, assistant_id):
    """获取智能体详情（用于多智能体路由时确认子智能体类型等）"""
    result = api_request(platform_url, token,
                          f"/api/app/at/api/v1/assistant/{assistant_id}", method="GET")
    if result.get("code") == 200:
        return result.get("result"), None
    return None, result.get("msg", "获取详情失败")


def detect_route_hint(answer):
    """检测 answer 是否是『已路由到 X，请...』之类的提示（type=4 路由 type=1/3 时服务端返回）"""
    if not answer:
        return False
    keywords = ["已为您匹配", "请按提示", "请填写", "智能体，请"]
    return any(kw in answer for kw in keywords)


# =============================================================================
# 5. main
# =============================================================================

def run_one_round(platform_url, token, session_id, question,
                  history=None, knowledge_bases=None, knowledge_base_only=False,
                  prompt_id=None, related_session_ids=None, flag=0,
                  no_stream=False, as_json=False, quiet=False,
                  raw_frames=None):
    """执行一轮 WS 对话并流式打印"""
    def on_chunk(delta):
        if not no_stream and not as_json and not quiet:
            sys.stdout.write(delta)
            sys.stdout.flush()

    def on_step(steps):
        if not no_stream and not as_json and not quiet:
            print_step_progress(steps)

    return chat_via_ws(
        platform_url, token, session_id, question,
        history=history,
        knowledge_bases=knowledge_bases,
        knowledge_base_only=knowledge_base_only,
        prompt_id=prompt_id,
        related_session_ids=related_session_ids,
        flag=flag,
        on_chunk=on_chunk,
        on_step=on_step,
        raw_frames=raw_frames,
    )


def main():
    parser = argparse.ArgumentParser(
        description="与小禹AI中台智能体对话（支持 type=0/1/3/4）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    # 目标会话/智能体（二选一）
    session_group = parser.add_mutually_exclusive_group(required=True)
    session_group.add_argument("--session-id", "-s", help="已有会话ID（多轮对话用）")
    session_group.add_argument("--assistant-id", "-a", help="智能体ID（自动创建新会话）")

    # 问题
    parser.add_argument("--question", "-q", required=True, help="提问内容")
    parser.add_argument("--name", "-n", default="",
                        help="会话标题（仅在 --assistant-id 创建新会话时生效）")

    # 知识库 / 文件
    parser.add_argument("--knowledge-base-id", "-k", help="知识库ID（限定答案来源）")
    parser.add_argument("--file-id", "-f", help="文件ID（限定答案来源）")
    parser.add_argument("--knowledge-base-only", action="store_true",
                        help="仅从知识库内寻找答案；为 false 时若知识库无答案则用模型知识兜底")
    parser.add_argument("--knowledge-bases", "-K", nargs="+",
                        help="多知识库ID列表（与 --knowledge-base-only 配合）")
    parser.add_argument("--prompt-id", type=int, help="指令ID")

    # 多智能体路由相关
    parser.add_argument("--related-session-ids", nargs="+",
                        help="相关的会话ID列表（多智能体路由到子智能体时用；一般无需手动指定）")
    parser.add_argument("--no-auto-route", action="store_true",
                        help="关闭自动多智能体接力（默认：当 type=4 路由到 type=1/3 子智能体时，自动建子会话继续问答）")

    # 历史（多轮）
    parser.add_argument("--history-file",
                        help="历史 JSON 文件路径（多轮对话：上次输出的 history 写入文件后传入）")

    # 行为控制
    parser.add_argument("--abort", action="store_true",
                        help="发送 flag=1 中断服务端响应（用于中断正在进行的对话）")

    # 输出格式
    parser.add_argument("--no-stream", action="store_true",
                        help="不流式打印，等完整结果一次性输出")
    parser.add_argument("--json", "-j", action="store_true",
                        help="输出原始 JSON（含所有帧、source、steps 等）")
    parser.add_argument("--quiet", action="store_true",
                        help="安静模式，只输出答案本身")

    args = parser.parse_args()

    if not HAS_WS:
        print("❌ 缺少依赖 websocket-client。请运行：", file=sys.stderr)
        print("   pip install --target scripts/libs websocket-client", file=sys.stderr)
        sys.exit(2)

    platform_url, token = load_config()

    # --- 拿/建 session_id ---
    if args.session_id:
        session_id = args.session_id
        user_id = None
    else:
        user_id, err = get_user_id(platform_url, token)
        if not user_id:
            print(json.dumps({"error": f"获取 user_id 失败: {err}"}, ensure_ascii=False))
            sys.exit(1)
        session_id, err = create_session(
            platform_url, token, user_id, args.assistant_id,
            name=args.name,
            knowledge_base_id=args.knowledge_base_id or "",
            file_id=args.file_id or "",
        )
        if not session_id:
            print(json.dumps({"error": f"创建会话失败: {err}"}, ensure_ascii=False))
            sys.exit(1)
        if not args.quiet and not args.json:
            print(f"✅ 已创建会话: {session_id}  (下次复用: --session-id {session_id})\n",
                  file=sys.stderr)

    # --- 加载历史 ---
    history = None
    if args.history_file and os.path.exists(args.history_file):
        try:
            with open(args.history_file, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception as e:
            print(f"⚠️ 加载历史失败（已忽略）: {e}", file=sys.stderr)

    # --- 推导 knowledge_bases ---
    kb_list = args.knowledge_bases or ([args.knowledge_base_id] if args.knowledge_base_id else [])

    # --- 第一轮对话 ---
    raw_frames_all = [] if args.json else None
    flag = 1 if args.abort else 0

    try:
        result = run_one_round(
            platform_url, token, session_id, args.question,
            history=history,
            knowledge_bases=kb_list,
            knowledge_base_only=args.knowledge_base_only,
            prompt_id=args.prompt_id,
            related_session_ids=args.related_session_ids,
            flag=flag,
            no_stream=args.no_stream,
            as_json=args.json,
            quiet=args.quiet,
            raw_frames=raw_frames_all,
        )
    except Exception as e:
        print(f"\n❌ 对话失败: {e}", file=sys.stderr)
        sys.exit(1)

    # --- 多智能体自动接力 ---
    # 当 type=4 多智能体路由到 type=1/3 子智能体时，服务端只返回路由提示 + next_assistant_id，
    # 不会自动执行子智能体。客户端需要：
    #   1. 拿到 next_assistant_id
    #   2. 为子智能体建新会话
    #   3. 用新会话 WS 对话，传 related_session_ids = [父会话ID]
    # 本脚本默认自动完成这一接力（除非 --no-auto-route）。
    routing_hops = []
    cur_session_id = session_id
    cur_question = args.question
    cur_history = result["history"]
    hops = 0
    MAX_HOPS = 5  # 防止死循环

    while (not args.no_auto_route
           and result.get("next_assistant_id")
           and detect_route_hint(result.get("answer", ""))
           and hops < MAX_HOPS):
        hops += 1
        next_aid = result["next_assistant_id"]

        # 拿子智能体详情（主要用于打印路由信息）
        sub_detail, _ = get_assistant_detail(platform_url, token, next_aid)
        sub_name = (sub_detail or {}).get("assistant_name", next_aid)
        sub_type = (sub_detail or {}).get("assistant_type", "?")

        if not args.quiet and not args.json:
            sys.stdout.write("\n")  # 流式输出换行
            print(f"\n🔀 接力 {hops}: 路由到子智能体 [{sub_name}] (type={sub_type})",
                  file=sys.stderr)
            print(f"   子智能体 ID: {next_aid}", file=sys.stderr)

        # 为子智能体建新会话
        if not user_id:
            user_id, err = get_user_id(platform_url, token)
            if not user_id:
                print(f"❌ 接力时获取 user_id 失败: {err}", file=sys.stderr)
                break
        sub_session_id, err = create_session(
            platform_url, token, user_id, next_aid,
            name=f"接力-{sub_name}",
        )
        if not sub_session_id:
            print(f"❌ 接力时创建子会话失败: {err}", file=sys.stderr)
            break
        if not args.quiet and not args.json:
            print(f"   子会话 ID: {sub_session_id}（携带父会话 {cur_session_id}）",
                  file=sys.stderr)

        # 跟子智能体对话，传 related_session_ids=[父会话ID]
        sub_raw_frames = [] if args.json else None
        try:
            sub_result = run_one_round(
                platform_url, token, sub_session_id, cur_question,
                history=None,  # 子智能体是新会话，无历史
                knowledge_bases=kb_list,
                knowledge_base_only=args.knowledge_base_only,
                prompt_id=args.prompt_id,
                related_session_ids=[cur_session_id],  # 关键：传父会话 ID
                flag=flag,
                no_stream=args.no_stream,
                as_json=args.json,
                quiet=args.quiet,
                raw_frames=sub_raw_frames,
            )
        except Exception as e:
            print(f"\n❌ 接力对话失败: {e}", file=sys.stderr)
            break

        routing_hops.append({
            "hop": hops,
            "sub_assistant_id": next_aid,
            "sub_assistant_name": sub_name,
            "sub_assistant_type": sub_type,
            "parent_session_id": cur_session_id,
            "sub_session_id": sub_session_id,
            "result": sub_result,
            "raw_frames": sub_raw_frames,
        })

        # 把"接力前"的 raw_frames 合并到总 frames
        if raw_frames_all is not None and sub_raw_frames:
            raw_frames_all.extend(sub_raw_frames)

        # 切换到子结果，看是否还需要继续接力
        result = sub_result
        cur_session_id = sub_session_id
        cur_history = sub_result["history"]

    # --- 输出 ---
    if not args.no_stream and not args.json and not args.quiet:
        sys.stdout.write("\n")
        sys.stdout.flush()

    if args.json:
        out = {
            "session_id": session_id,
            "final_session_id": cur_session_id,  # 最终给出答案的会话 ID
            "question": args.question,
            "answer": result["answer"],
            "history": result["history"],
            "source": result["source"],
            "steps": result["steps"],
            "message_id": result["message_id"],
            "questions": result["questions"],
            "status": result["status"],
            "model_amount": result["model_amount"],
            "frames_count": result["frames_count"],
            "routing_hops": [
                {
                    "hop": r["hop"],
                    "sub_assistant_id": r["sub_assistant_id"],
                    "sub_assistant_name": r["sub_assistant_name"],
                    "sub_assistant_type": r["sub_assistant_type"],
                    "parent_session_id": r["parent_session_id"],
                    "sub_session_id": r["sub_session_id"],
                    "frames_count": r["result"]["frames_count"],
                    "answer": r["result"]["answer"][:200],  # 接力前的提示答案
                }
                for r in routing_hops
            ],
            "raw_frames": raw_frames_all,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    if args.quiet:
        print(result["answer"])
    else:
        # 友好输出
        if result["steps"]:
            print(f"\n📋 执行步骤:", file=sys.stderr)
            for s in result["steps"]:
                line = f"  • {s.get('name', s.get('id', '?'))} [{s.get('status')}"
                if s.get("result"):
                    line += f": {s['result']}"
                line += "]"
                if s.get("error"):
                    line += f" ❌ {s['error']}"
                print(line, file=sys.stderr)

        if result["source"]:
            print(f"\n📚 答案来源:", file=sys.stderr)
            for i, src in enumerate(result["source"][:5], 1):
                if isinstance(src, dict):
                    print(f"  {i}. {src.get('file_name') or src.get('name') or src}",
                          file=sys.stderr)
                else:
                    print(f"  {i}. {src}", file=sys.stderr)

        if result["questions"]:
            print(f"\n💡 推荐问题:", file=sys.stderr)
            for i, q in enumerate(result["questions"][:5], 1):
                print(f"  {i}. {q}", file=sys.stderr)

        total_frames = result["frames_count"] + sum(r["result"]["frames_count"] for r in routing_hops)
        print(f"\n📊 统计: 总 {total_frames} 帧"
              f"{'（含 ' + str(len(routing_hops)) + ' 次接力）' if routing_hops else ''}"
              f", message_id={result['message_id']}",
              file=sys.stderr)

        # 提示多轮
        if args.session_id is None and user_id and not routing_hops:
            print(f"\n🔁 继续提问: --session-id {session_id} --question \"下一个问题\"",
                  file=sys.stderr)
        elif routing_hops:
            print(f"\n💡 本次对话经过多智能体接力，最终答案由 [{routing_hops[-1]['sub_assistant_name']}] 给出。",
                  file=sys.stderr)
            print(f"   若要复用最终子会话: --session-id {cur_session_id}",
                  file=sys.stderr)


if __name__ == "__main__":
    main()
