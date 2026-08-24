# 下载链路实测（get_template.py 链路）

> 目的：验证「从知识库下载模板 DOCX 到本地」整条链路是否通。
> 适用范围：简历写手（`get_template.py` / `generate_preview.py`）与 AutoXiaoyuAI 的下载类操作共用同一套链路（token → 列库 → 列文件 → 签名下载）。
> 结论记录：每次实测后把结果（成功/失败 + 报错原文）追加到文末「实测记录」。

## 链路总览

```
GetXiaoyuAIToken（拿 token）
   ↓ config.json
search_knowledge_bases.py（找知识库 ID）
   ↓
list_files.py（列文件 → file_id）
   ↓
get_template.py --file-id（签名下载 → 本地 docx）
```

关键前提：**token 必须先就绪**（`GetXiaoyuAIToken/assets/config.json` 存在且含有效 token），否则 `load_config()` 直接退出。token 会过期，过期返回 401，需重新获取。

## 第 0 步：拿 token（必须先做，需用户手动 CAS 登录）

```bash
cd <skills根>/GetXiaoyuAIToken
python scripts/get_token.py
```

- 弹真实浏览器 → 用户校园账号登录 CAS → 脚本自动提取 token 写入 `assets/config.json`。
- 判定：输出 JSON 含 `"config_path"` 即成功。

## 第 1 步：找知识库

```bash
cd <skills根>/简历写手
python scripts/search_knowledge_bases.py --keyword "简历"
```

- 判定：列表出现「简历优化资料库(JLMB)」，记下 `knowledge_base_id`。

## 第 2 步：列文件拿 file_id

```bash
python scripts/list_files.py --parent-id <知识库ID>
```

- 出现 `01_模版库` 等子目录 → 继续用子目录 ID 作 `--parent-id` 往下层列，直到列出 docx 文件，记下一个 `file_id`。

## 第 3 步：实测下载

```bash
python scripts/get_template.py --file-id <file_id> --output "<本机路径>/模板.docx"
```

### 判定标准

| 结果 | 含义 | 下一步 |
|------|------|--------|
| ✅ `已下载模板：...（xxx 字节）` | 全链路通（含内网存储可访问） | 可继续做版式复刻/占位符化 |
| ❌ `获取下载链接失败` / `下载链接为空` | API 层正常但拿不到签名 URL | 打印 `detail` 看具体 code/msg |
| ❌ 请求超时 / 连不上存储端口 | 签名 URL 指向内网存储（如 `192.168.250.52:12001`），**校园网外不通** | 换校园网内机器重试；纯内容参考改用 `generate_preview.py` |

> **限制层级（实测确认）**：签名 URL 的 host 是私网 IP `192.168.250.52:12001`（独立文件存储服务），`status=0/1/-1` 三种文件类型**全部**指向该内网地址；平台 **API 层（域名）公网可达**（token/列库/列文件/预览全通）。即：限制只在「文件存储端口」这一环——私网 IP 仅校园网内可路由。
> **不用校园网获取原始 docx 的可行路径**：
> 1. 学校 VPN（WebVPN / EasyConnect / SSL VPN 等）—— 连上后私网地址可路由，`get_template.py` 直接可用；
> 2. 校园网内机器下载后中转（网盘/微信等）；
> 3. 公网获取**内容**（非原文件）：`generate_preview.py`（走平台域名，已验证通）。
| ❌ 401 | token 过期 | 重跑第 0 步 |

## 备选：不下载也能看内容（校园网外可用）

```bash
python scripts/generate_preview.py --file-id <file_id> --file-name "模板.docx" --save --output-dir ./preview_output
```

- 平台侧转码：拿到模板的 **Markdown 全文 + 嵌入图片**，本地无需 docx 解析器。
- 用途：LLM 学习模板风格/结构作「风格参考」，无需真实下载。

## 实测记录

| 结果 | 现象 / 报错 | 结论 |
|------|------------|------|
| ⚠️ 部分通 | token ✅ 获取成功；列库 ✅ 命中「简历模版」；列文件 ✅ 钻取到 01_模版库 docx；get_template.py ❌ 签名 URL 指向内网存储 192.168.250.52 连接超时（WinError 10060）；generate_preview.py ✅ 拿到 3.3KB Markdown 全文 | 下载需校园网内机器；内容参考用 generate_preview.py 即可 |
