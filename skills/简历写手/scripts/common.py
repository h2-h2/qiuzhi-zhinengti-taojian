# common.py：简历写手 公共模块 - 小禹AI中台 API 请求与配置读取
# -*- coding: utf-8 -*-
"""
简历写手 公共模块 - 小禹AI中台 API 请求与配置读取

所有脚本共用此模块读取配置和发起 API 请求。

平台地址硬编码为小禹AI中台默认地址，无需配置 platform_url 即可直接使用；
token 仍从 GetXiaoyuAIToken 的 config.json 读取（缺 token 会给出明确提示）。
"""

import json
import os
import sys

# 兼容 urllib (Python 标准库，零依赖)
try:
    from urllib.request import Request, urlopen
    from urllib.error import URLError, HTTPError
except ImportError:
    pass


# 小禹AI中台默认平台地址（校园部署固定地址，无需用户配置）
DEFAULT_PLATFORM_URL = "https://ai.gdsdxy.edu.cn:30845"


def find_config():
    """查找配置文件：优先 GetXiaoyuAIToken 的 config（共享配置），其次自身目录

    注意：即使没有配置文件，本 skill 也能用 DEFAULT_PLATFORM_URL 兜底，
    只是 token 必须通过其他方式（环境变量 XIAOYUAI_TOKEN）或先运行 GetXiaoyuAIToken 获取。
    """
    script_dir = os.path.dirname(os.path.abspath(__file__))
    skill_root = os.path.dirname(script_dir)
    skills_dir = os.path.dirname(skill_root)

    # 优先读 GetXiaoyuAIToken 的配置（共享 token 和 platform_url）
    # 同时兼容「用户级技能目录」与「项目级技能目录」两种安装位置
    home = os.path.expanduser("~")
    user_skills_dir = os.path.join(home, ".workbuddy", "skills")
    candidates = [
        os.path.join(skills_dir, "GetXiaoyuAIToken", "assets", "config.json"),
        os.path.join(skills_dir, "GetXiaoyuAIToken", "config.json"),
        os.path.join(user_skills_dir, "GetXiaoyuAIToken", "assets", "config.json"),
        os.path.join(user_skills_dir, "GetXiaoyuAIToken", "config.json"),
        os.path.join(skill_root, "assets", "config.json"),
        os.path.join(skill_root, "config.json"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    # 默认返回 GetXiaoyuAIToken 的路径（报错提示更明确）
    return candidates[0]


def load_config():
    """读取配置文件，返回 (platform_url, token)

    platform_url 缺失时自动使用 DEFAULT_PLATFORM_URL（小禹AI校园部署固定地址），
    因此用户无需配置 platform_url 即可直接使用本 skill。

    token 缺失时：优先从环境变量 XIAOYUAI_TOKEN 读取；都缺失则提示用户先运行 GetXiaoyuAIToken。
    """
    config_path = find_config()

    platform_url = DEFAULT_PLATFORM_URL
    token = os.environ.get("XIAOYUAI_TOKEN", "")

    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8-sig") as f:
                config = json.load(f)
            # 配置文件中的 platform_url 优先（一般也是同一个地址，但允许覆盖）
            cfg_url = config.get("platform_url", "").rstrip("/")
            if cfg_url:
                platform_url = cfg_url
            # 配置文件中的 token 优先于环境变量
            cfg_token = config.get("token", "")
            if cfg_token:
                token = cfg_token
        except (json.JSONDecodeError, OSError):
            # 配置文件损坏时静默回退到默认值，下面再校验 token
            pass

    if not token:
        print(json.dumps({
            "error": "未找到 token。请先运行 GetXiaoyuAIToken skill 获取 token，"
                     "或设置环境变量 XIAOYUAI_TOKEN。"
        }, ensure_ascii=False))
        sys.exit(1)

    return platform_url.rstrip("/"), token


def api_request(platform_url, token, path, body=None, method=None):
    """发起小禹AI API 请求，返回解析后的 JSON dict

    method 默认根据 body 推断：有 body 用 POST，无 body 用 GET。
    也可显式传入 method 覆盖。
    兼容 HTTPS 自签/内网证书（自动回退到不校验证书）。
    """
    url = f"{platform_url}{path}"
    headers = {
        "Access-Token": token,
        "Content-Type": "application/json",
    }

    if method is None:
        method = "POST" if body else "GET"

    data = json.dumps(body).encode("utf-8") if body and method != "GET" else None
    req = Request(url, data=data, headers=headers, method=method)

    try:
        # HTTPS 自签/内网证书兼容
        try:
            with urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except URLError:
            import ssl
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with urlopen(req, timeout=30, context=ctx) as resp:
                raw = resp.read()

        # 处理 gzip 压缩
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


def format_file_size(size_bytes):
    """格式化文件大小"""
    if size_bytes <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    size = float(size_bytes)
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return f"{size:.1f} {units[i]}"
