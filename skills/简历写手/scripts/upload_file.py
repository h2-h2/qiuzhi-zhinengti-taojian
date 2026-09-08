# upload_file.py：把生成的简历 DOCX 上传到小禹AI中台，返回 file_id
# -*- coding: utf-8 -*-
"""
upload_file.py - 把生成的简历 DOCX 上传到小禹AI中台，返回 file_id

用法:
  python upload_file.py --file 简历.docx
  python upload_file.py --file 简历.docx --parent-id <KB或文件夹ID>   # 若上传需归属
  python upload_file.py --file 简历.docx --endpoint /api/as/file/upload
  python upload_file.py --file 简历.docx --discover        # 探测可用上传端点

说明:
  - 平台"上传接口"未在文档中。本脚本内置一组候选端点自动探测；首次使用建议先 --discover。
  - 命中后把端点写回 assets/upload_config.json，下次自动复用（也可用 --endpoint 强制覆盖）。

注意事项:
  - 上传需要文件归属（parentId/知识库）；学生账号无知识库权限时该链路不可用
    （端点存在但返回 code:5），此时请直接本地交付 docx（generate_resume_docx.py），
    一般场景用「HTML 转豆包」即可，无需下载链接。
  - 上传成功后取回：预览（generate_preview.py）得到的是解析后的 Markdown；
    下载原文件（generate_download_url.py --status 0）才是原始 docx，且需校园内网。
"""

import argparse
import json
import os
import sys
import io
import uuid
import mimetypes

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_config

try:
    from urllib.request import urlopen, Request
    from urllib.error import URLError, HTTPError
except ImportError:
    pass

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_CONFIG_PATH = os.path.join(SKILL_DIR, "assets", "upload_config.json")

# 候选上传端点（按实测排序：第一个是已探明存在的真实端点，第一个命中即停）
CANDIDATE_ENDPOINTS = [
    "/api/app/at/api/v1/file/upload",
    "/api/as/file/upload",
    "/api/as/file/uploadFile",
    "/api/file/upload",
    "/api/as/file/upload/file",
    "/api/as/resource/upload",
]

CONTENT_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
}


def build_multipart(fields, file_name, file_data):
    """手工构造 multipart/form-data 请求体（标准库零依赖）"""
    boundary = "----XiaoyuResumeBoundary" + uuid.uuid4().hex[:16]
    ct = CONTENT_TYPES.get(os.path.splitext(file_name)[1].lower(), "application/octet-stream")
    parts = []
    for k, v in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
        )
    parts.append(
        f'--{boundary}\r\n'
        f'Content-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
        f'Content-Type: {ct}\r\n\r\n'
    )
    body = "".join(parts).encode("utf-8") + file_data + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


def do_upload(platform_url, token, endpoint, file_name, file_data, parent_id):
    url = f"{platform_url}{endpoint}"
    fields = {"fileName": file_name}
    if parent_id:
        fields["parentId"] = parent_id
        fields["parent_id"] = parent_id
    body, ctype = build_multipart(fields, file_name, file_data)
    headers = {
        "Access-Token": token,
        "Content-Type": ctype,
    }
    req = Request(url, data=body, headers=headers, method="POST")
    try:
        with urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except URLError:
        import ssl
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            with urlopen(req, timeout=60, context=ctx) as resp:
                raw = resp.read()
        except HTTPError as e:
            raw = e.read()
        except URLError as e:
            return {"ok": False, "endpoint": endpoint, "error": f"网络错误: {e.reason}"}
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return {"ok": False, "endpoint": endpoint, "error": "返回非 JSON",
                "raw": raw.decode("utf-8", "replace")[:300]}
    # 判定是否成功拿到医院 file_id
    code = parsed.get("code")
    result = parsed.get("result") or {}
    file_id = (
        result.get("file_id")
        or result.get("fileId")
        or result.get("id")
        or result.get("fid")
        or parsed.get("file_id")
        or parsed.get("fileId")
    )
    if file_id:
        return {"ok": True, "endpoint": endpoint, "file_id": str(file_id),
                "code": code, "raw": parsed}
    return {"ok": False, "endpoint": endpoint, "code": code,
            "error": "未在其中找到 file_id", "raw": parsed}


def save_endpoint(endpoint):
    os.makedirs(os.path.dirname(UPLOAD_CONFIG_PATH), exist_ok=True)
    with open(UPLOAD_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump({"upload_endpoint": endpoint}, f, ensure_ascii=False, indent=2)


def load_endpoint():
    if os.path.exists(UPLOAD_CONFIG_PATH):
        try:
            with open(UPLOAD_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f).get("upload_endpoint")
        except Exception:
            return None
    return None


def main():
    parser = argparse.ArgumentParser(description="上传简历到小禹AI中台")
    parser.add_argument("--file", "-f", required=True, help="要上传的本地文件路径")
    parser.add_argument("--parent-id", "-p", help="归属的知识库/文件夹 ID（部分端点必需）")
    parser.add_argument("--endpoint", "-e", help="强制指定上传端点（覆盖探测/缓存）")
    parser.add_argument("--discover", action="store_true",
                        help="探测所有候选端点并报告哪个可用（不实际上传业务文件）")
    parser.add_argument("--json", "-j", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print(json.dumps({"error": f"文件不存在：{args.file}"}, ensure_ascii=False))
        sys.exit(1)

    platform_url, token = load_config()

    with open(args.file, "rb") as fh:
        file_data = fh.read()
    file_name = os.path.basename(args.file)

    # ---- 探测模式 ----
    if args.discover:
        print("开始探测上传端点（用真实文件试传，命中即返回 file_id）...")
        report = []
        for ep in CANDIDATE_ENDPOINTS:
            r = do_upload(platform_url, token, ep, file_name, file_data, args.parent_id)
            report.append({"endpoint": ep, "ok": r.get("ok"),
                           "file_id": r.get("file_id"), "code": r.get("code"),
                           "error": r.get("error")})
            if r.get("ok"):
                save_endpoint(ep)
                print(f"✅ 命中端点：{ep}  →  file_id={r['file_id']}（已缓存）")
                break
            else:
                print(f"❌ {ep}：{r.get('error')}  code={r.get('code')}")
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    # ---- 正式上传 ----
    endpoint = args.endpoint or load_endpoint() or CANDIDATE_ENDPOINTS[0]
    # 若缓存端点不在候选列表且用户未强制，则从候选第一个开始（兼容手动配置）
    r = do_upload(platform_url, token, endpoint, file_name, file_data, args.parent_id)
    if r.get("ok"):
        save_endpoint(endpoint)
        report = {"file_id": r["file_id"], "upload_endpoint": endpoint,
                  "file_name": file_name}
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"✅ 上传成功")
            print(f"   file_id: {r['file_id']}")
            print(f"   端点:    {endpoint}")
            print(f"\n下一步：python scripts/generate_download_url.py --file-id {r['file_id']}")
        return

    # 失败后自动尝试其余候选端点
    print(f"⚠️ 端点 {endpoint} 未返回 file_id，尝试其余候选端点...", file=sys.stderr)
    for ep in CANDIDATE_ENDPOINTS:
        if ep == endpoint:
            continue
        r2 = do_upload(platform_url, token, ep, file_name, file_data, args.parent_id)
        if r2.get("ok"):
            save_endpoint(ep)
            report = {"file_id": r2["file_id"], "upload_endpoint": ep, "file_name": file_name}
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print(f"✅ 上传成功（自动切换到端点 {ep}）")
                print(f"   file_id: {r2['file_id']}")
                print(f"\n下一步：python scripts/generate_download_url.py --file-id {r2['file_id']}")
            return

    print(json.dumps({"error": "所有候选上传端点均未成功", "last": r,
                      "hint": "运行 --discover 查看各端点返回，或检查 --parent-id 是否必需"},
                     ensure_ascii=False))
    sys.exit(1)


if __name__ == "__main__":
    main()
