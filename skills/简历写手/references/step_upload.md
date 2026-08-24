# 上传接口说明（step_upload）

> 小禹AI中台**没有文档化文件上传接口**，但平台本身支持上传（工作流的 `file-list` 输入就会上传文件）。
> 本技能通过 `upload_file.py` 自动探测可用端点，无需手工猜。

## 何时需要上传（先判断，多数场景不需要）

上传的目的是把简历文件放进中台（拿到 `file_id`），仅在这些场景需要：

- 需要让**中台智能体引用这份文件**（chat 传 `--file-id`）；
- 需要给 HR **下载原文件**的链接（在线交付原 docx）。

**多数场景不需要上传**：简历交付默认走**本地 docx**（`generate_resume_docx.py`）或
**HTML 转豆包**（get_template 降级 HTML / 输出 HTML 给豆包转 Word），无需 file_id、无需链接。

> 取回类型说明：docx 上传后，
> - **预览**（`generate_preview.py`）→ 得到解析后的 **Markdown**（文本内容，非 docx）；
> - **下载原文件**（`generate_download_url.py --status 0`）→ 才是**原始 docx**（平台保留原文件），且需校园内网访问存储。

## 权限约束（重要）

- 上传需要文件归属（parentId/知识库）；
- **学生账号无知识库访问权限时，上传链路不可用**（端点存在但返回 `code:5`）；
- 无权限时请直接本地交付 docx 或走 HTML 转豆包，不要依赖上传/链接。

## 首次使用：先探测端点

```bash
# 确保 GetXiaoyuAIToken 已登录（config.json 有有效 token）
python scripts/upload_file.py --file 简历.docx --discover
```

脚本会用真实文件依次试传候选端点，命中一个即：

- 把 `file_id` 打印出来
- 把命中的端点写入 `assets/upload_config.json`，后续自动复用

候选端点列表（在 `upload_file.py` 顶部的 `CANDIDATE_ENDPOINTS`）：
`/api/app/at/api/v1/file/upload`、`/api/as/file/upload`、`/api/as/file/uploadFile`、
`/api/file/upload`、`/api/as/file/upload/file`、`/api/as/resource/upload`

## 端点现状

- `POST /api/app/at/api/v1/file/upload` 真实存在，但返回 `code:5`（业务错误，非网络/路径错误）；
- `code:5` = 请求参数/字段不符（multipart 字段名为 `file`，仍需必填归属项 parentId/知识库）；
- 其余候选端点路径不存在（返回非 JSON）；
- 上传 API 主机 = `platform_url`（可连通）；下载签名 URL 指向**内网存储**（如 `192.168.250.52:12001`），
  校园网外不可达 —— 下载原文件需校园网环境。

## 正常上传（仅账号具备知识库/上传权限时）

```bash
python scripts/upload_file.py --file 简历.docx
# → 输出 file_id

# 若某端点要求文件必须归属某个知识库/文件夹：
python scripts/upload_file.py --file 简历.docx --parent-id <KB或文件夹ID>
```

拿到 `file_id` 后，按需生成原文件下载链接（仅特殊场景需要在线交付时用）：

```bash
python scripts/generate_download_url.py --file-id <file_id>
```

## 强制指定端点 / 缓存

- `--endpoint /api/as/file/upload`：强制覆盖（也会写回缓存）
- 命中后自动缓存到 `assets/upload_config.json`，下次直接复用
- 想换端点：删除 `assets/upload_config.json` 或重新 `--discover`

## 兜底方案（若自动上传始终失败）

1. **缺 parentId**：绝大多数上传接口要求文件归属某个知识库或文件夹。先在小禹平台建一个
   **「简历生成」专用知识库**（或用模板所在库的 ID），把它的 ID 传给 `--parent-id`。
2. **前端抓包定位**：用 `web-access` 技能打开小禹平台"上传文件"界面，抓取实际上传请求，
   把真实 URL/字段填进 `--endpoint` 与 `upload_file.py` 的 `build_multipart` 即可。
3. **不依赖上传**：本地交付 docx / HTML 转豆包即可满足大部分交付场景。

## 响应解析

脚本在返回 JSON 里查找 `file_id` / `fileId` / `id` / `fid`（兼容不同命名），命中即视为成功。
