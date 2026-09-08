# -*- coding: utf-8 -*-
"""
GetXiaoyuAIToken - 从小禹AI中台（XiaoyuAI）获取登录 token

使用方法:
  python get_token.py                  # 默认使用校内统一认证(CAS)登录

流程:
  1. 以 headed 模式启动浏览器（优先 Chrome > Edge > Chromium），打开校内统一认证登录页
  2. 等待用户在浏览器中完成 CAS 登录，CAS 自动跳转到小禹AI中台
  3. 轮询 localStorage 中的 token 字段
  4. 检测到 token 后写入配置文件，输出 JSON 结果

输出:
  成功时输出 JSON: {"token": "xxx", "config_path": "...", "loginInfo": {...}, ...}
  失败时输出 JSON: {"error": "错误信息"}
"""

import sys
import json
import time
import os
import io

# Windows 控制台 UTF-8 输出
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ==================== 固定配置（校内部署） ====================
# 小禹AI中台 API 地址（供 AutoXiaoyuAI 等其他 skill 调用接口）
DEFAULT_PLATFORM_URL = "https://ai.gdsdxy.edu.cn:30845"

# 校内统一认证(CAS)登录地址，登录成功后自动跳转到小禹AI中台
DEFAULT_CAS_LOGIN_URL = (
    "https://rz3.gdsdxy.edu.cn/cas/login"
    "?service=https%3A%2F%2Fai.gdsdxy.edu.cn%3A30845%2Fasset%2F"
)
# ===============================================================


def find_config():
    """查找 config.json，优先 assets/ 目录，其次脚本所在目录"""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    skill_root = os.path.dirname(script_dir)
    candidates = [
        os.path.join(skill_root, "assets", "config.json"),
        os.path.join(skill_root, "config.json"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    # 返回默认路径（用于写入新配置）
    return candidates[0]


def load_config(config_path):
    """读取已有配置"""
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    return {}


def save_config(config_path, platform_url, token):
    """保存 platform_url 和 token 到配置文件"""
    config = load_config(config_path)
    config["platform_url"] = platform_url
    config["token"] = token
    config_dir = os.path.dirname(config_path)
    os.makedirs(config_dir, exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    print(f"[INFO] 配置已保存到: {config_path}", flush=True)


def load_config_or_default():
    """读取配置，platform_url 默认使用校内固定地址，不再交互式询问"""
    config_path = find_config()
    config = load_config(config_path)

    # 优先使用配置文件中的 platform_url，没有则用默认校内地址
    platform_url = config.get("platform_url") or DEFAULT_PLATFORM_URL
    platform_url = platform_url.rstrip("/")

    return platform_url, config_path


def launch_browser(playwright):
    """启动浏览器，优先系统已装的 Chrome/Edge，避免下载 Chromium"""
    for channel in ["chrome", "msedge"]:
        try:
            return playwright.chromium.launch(headless=False, channel=channel)
        except Exception:
            continue
    return playwright.chromium.launch(headless=False)


def wait_for_token(context, timeout_sec=300, poll_interval=2):
    """轮询等待 localStorage 中出现 token。

    遍历 context 的所有标签页：CAS 登录后可能在新标签打开中台，
    只盯第一个 page 会永远读不到 token。
    """
    elapsed = 0
    while elapsed < timeout_sec:
        for page in context.pages:
            try:
                token = page.evaluate("localStorage.getItem('token')")
                if token:
                    return token
            except Exception:
                pass
        time.sleep(poll_interval)
        elapsed += poll_interval
    return None


def extract_extra_info(context):
    """提取 loginInfo 等附加信息（跳过 backgroundImage 等大字段）"""
    result = {}
    extra_keys = ["loginInfo", "userInfo", "shareId", "nick_name"]
    for page in context.pages:
        for key in extra_keys:
            if key in result:
                continue
            try:
                val = page.evaluate(f"localStorage.getItem('{key}')")
                if val:
                    try:
                        result[key] = json.loads(val)
                    except (json.JSONDecodeError, TypeError):
                        result[key] = val
            except Exception:
                pass
    return result


def main():
    config_path = find_config()

    # 支持命令行传参覆盖 platform_url（默认使用校内固定地址）
    if len(sys.argv) >= 2:
        platform_url = sys.argv[1].rstrip("/")
    else:
        platform_url, config_path = load_config_or_default()

    # 直接打开中台地址，由中台自行重定向到 CAS 并生成正确的回跳地址。
    # 硬编码 CAS + service=/asset/ 时，若该回跳路径已失效，登录后会跳到
    # about:blank，localStorage 永远不会写入 token（2026-09-08 实测）。
    login_url = DEFAULT_PLATFORM_URL

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"error": "playwright not installed. Run: pip install playwright"}, ensure_ascii=False))
        sys.exit(1)

    print(f"[INFO] 打开校内统一认证登录页面: {login_url}", flush=True)
    print("[INFO] 请在浏览器窗口中使用校园账号完成登录...", flush=True)

    with sync_playwright() as p:
        browser = launch_browser(p)
        # 忽略 HTTPS 证书错误（校内服务可能使用自签名证书）
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()

        try:
            page.goto(login_url, timeout=30000)
        except Exception as e:
            print(json.dumps({"error": f"无法打开登录页面: {e}"}, ensure_ascii=False))
            browser.close()
            sys.exit(1)

        token = wait_for_token(context)

        if not token:
            print(json.dumps({"error": "等待超时（300秒），未检测到 token。用户可能未完成登录。"}, ensure_ascii=False))
            browser.close()
            sys.exit(1)

        extra = extract_extra_info(context)
        browser.close()

    # 保存 token 到配置文件
    save_config(config_path, platform_url, token)

    result = {"token": token, "config_path": config_path, **extra}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
