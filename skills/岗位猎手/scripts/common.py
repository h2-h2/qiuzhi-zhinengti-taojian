# common.py：岗位猎手公共模块
# -*- coding: utf-8 -*-
"""
common.py - 岗位猎手公共模块

两件事：
  1) 小禹AI中台调用（token 唯一来源 = GetXiaoyuAIToken/assets/config.json，哪个稳定用哪个；
     ws 聊天协议与 AutoXiaoyuAI/chat_assistant.py 一致：answer 累积式，取最后一帧）。
  2) 读取「浏览器向导」产出的共享 browser_state.json（只读，绝不写）。
"""

import json
import os
import ssl
import sys

# Windows 控制台 UTF-8 输出
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
elif sys.stdout and hasattr(sys.stdout, "buffer"):
    import io
    _orig_stdout = sys.stdout  # 持有旧引用，避免其被 GC 时关闭底层 buffer
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

DEFAULT_PLATFORM_URL = "https://ai.gdsdxy.edu.cn:30845"

# 隔离的 websocket-client（本 skill 自带，零系统污染）
LIBS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libs")
if LIBS_DIR not in sys.path:
    sys.path.insert(0, LIBS_DIR)

try:
    import websocket  # noqa: F401
    HAS_WS = True
except ImportError:
    HAS_WS = False


# ---------------------------------------------------------------------------
# 中台配置（与 AutoXiaoyuAI.common 同款）
# ---------------------------------------------------------------------------

def find_config():
    """返回第一个「存在且含 token」的配置文件（token 唯一来源 = GetXiaoyuAIToken，哪个稳定用哪个）；
    全部无 token 时返回第一个存在的文件，便于给出明确报错。"""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    skill_root = os.path.dirname(script_dir)
    skills_dir = os.path.dirname(skill_root)
    candidates = [
        os.path.join(skills_dir, "GetXiaoyuAIToken", "assets", "config.json"),
        os.path.join(skills_dir, "GetXiaoyuAIToken", "config.json"),
        os.path.join(skill_root, "assets", "config.json"),
        os.path.join(skill_root, "config.json"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "GetXiaoyuAIToken", "assets", "config.json"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8-sig") as f:
                    cfg = json.load(f)
                if cfg.get("token"):
                    return path
            except (json.JSONDecodeError, OSError):
                continue
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return candidates[0]


def load_config():
    """返回 (platform_url, token)。缺 token 时给出明确提示并退出。"""
    config_path = find_config()
    platform_url = DEFAULT_PLATFORM_URL
    token = os.environ.get("XIAOYUAI_TOKEN", "")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8-sig") as f:
                config = json.load(f)
            cfg_url = (config.get("platform_url") or "").rstrip("/")
            if cfg_url:
                platform_url = cfg_url
            if config.get("token"):
                token = config["token"]
        except (json.JSONDecodeError, OSError):
            pass
    if not token:
        print(json.dumps({
            "error": "未找到小禹AI token。请先运行 GetXiaoyuAIToken 技能获取 token，或设置环境变量 XIAOYUAI_TOKEN。"
        }, ensure_ascii=False))
        sys.exit(1)
    return platform_url.rstrip("/"), token


def api_request(platform_url, token, path, body=None, method=None):
    url = f"{platform_url}{path}"
    headers = {"Access-Token": token, "Content-Type": "application/json"}
    if method is None:
        method = "POST" if body else "GET"
    data = json.dumps(body).encode("utf-8") if body and method != "GET" else None
    from urllib.request import Request, urlopen
    from urllib.error import URLError, HTTPError
    req = Request(url, data=data, headers=headers, method=method)
    try:
        try:
            with urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except URLError:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with urlopen(req, timeout=30, context=ctx) as resp:
                raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))
    except HTTPError as e:
        return {"code": e.code, "msg": str(e)}
    except URLError as e:
        return {"error": f"网络错误: {e.reason}"}
    except Exception as e:
        return {"error": f"请求失败: {e}"}


# ---------------------------------------------------------------------------
# 中台聊天（type 0/1/3/4 均可直接对话；answer 累积式取最后一帧）
# ---------------------------------------------------------------------------

def get_user_id(platform_url, token):
    result = api_request(platform_url, token, "/api/as/user/getUserInfo", method="GET")
    if result.get("code") != 200:
        return None, result.get("msg", "getUserInfo 失败")
    return result.get("result", {}).get("id"), None


def create_session(platform_url, token, user_id, assistant_id, name=""):
    body = {"assistant_id": assistant_id}
    if name:
        body["name"] = name
    result = api_request(platform_url, token,
                         f"/api/app/at/api/v1/assistant/session/{user_id}", body=body)
    if result.get("code") != 200:
        return None, result.get("msg", "创建会话失败")
    return result.get("result", {}).get("session_id"), None


def call_assistant(question, assistant_id, purpose="chat", timeout=180, name=""):
    """向小禹AI中台某智能体发起一轮对话，返回最终 answer（文本）。

    - 不支持 WS（缺 websocket-client）时抛 RuntimeError（由调用方转成干净 JSON 错误）。
    - type=3 工作流智能体在此走"聊天兜底"（生成文本/JSON 足够用）。
    """
    if not HAS_WS:
        raise RuntimeError("缺少 websocket-client 依赖。请运行: pip install --target scripts/libs websocket-client")
    platform_url, token = load_config()
    user_id, err = get_user_id(platform_url, token)
    if not user_id:
        raise RuntimeError(f"获取 user_id 失败: {err}")
    session_id, err = create_session(platform_url, token, user_id, assistant_id, name=name or purpose)
    if not session_id:
        raise RuntimeError(f"创建会话失败: {err}")

    host_port = platform_url.replace("https://", "").replace("http://", "").rstrip("/")
    ws_scheme = "wss" if platform_url.startswith("https") else "ws"
    ws_url = f"{ws_scheme}://{host_port}/api/app/at/api/v1/assistant/{session_id}/chat?access-token={token}"
    msg = {"question": question, "history": [], "knowledge_bases": [], "knowledge_base_only": False, "flag": 0}

    ctx_ssl = {"cert_reqs": ssl.CERT_NONE}
    ws = websocket.create_connection(ws_url, timeout=timeout, sslopt=ctx_ssl)
    ws.send(json.dumps(msg, ensure_ascii=False))
    answer = ""
    try:
        while True:
            try:
                raw = ws.recv()
            except Exception:
                break
            if not raw:
                break
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(data, dict) and data.get("answer"):
                answer = data["answer"]  # 累积式：每帧都是完整答案，取最后一帧
            if isinstance(data, dict) and data.get("status") == 2:
                break
    finally:
        try:
            ws.close()
        except Exception:
            pass
    return answer


# ---------------------------------------------------------------------------
# 读取「浏览器向导」共享状态（只读）
# ---------------------------------------------------------------------------

def find_browser_state():
    """多路径查找 browser_state.json（浏览器向导产出）。返回路径或 None。"""
    skills_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates = [
        os.environ.get("BROWSER_STATE_PATH", ""),
        os.path.join(skills_root, "浏览器向导", "assets", "browser_state.json"),
        os.path.join(os.path.expanduser("~"), ".workbuddy", "skills", "浏览器向导", "assets", "browser_state.json"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def load_browser_state():
    path = find_browser_state()
    if path:
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def get_shared_debug_port():
    """从共享状态读 CDP 端口；没有则返回 None（调用方再回退 config/默认 9222）。"""
    state = load_browser_state()
    port = state.get("browser", {}).get("debug_port")
    if port:
        try:
            return int(port)
        except (TypeError, ValueError):
            return None
    return None
