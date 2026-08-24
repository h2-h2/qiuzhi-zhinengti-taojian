# 步骤 6：生成下载链接

为已确认的文件生成临时下载链接。

**⚠️ file_id 必须来自步骤 3/4/5 的搜索或列举结果**，不可凭猜测或随意取值。

## 脚本

```
scripts/generate_download_url.py
```

## 用法

```bash
# 单个文件
python scripts/generate_download_url.py --file-id <文件ID>

# 批量生成
python scripts/generate_download_url.py --file-ids <ID1> <ID2> <ID3>

# 获取转码文件
python scripts/generate_download_url.py --file-id <文件ID> --status 1

# 输出原始 JSON
python scripts/generate_download_url.py --file-id <文件ID> --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--file-id` / `-i` | 单个文件 ID | - |
| `--file-ids` / `-I` | 多个文件 ID（批量） | - |
| `--status` / `-s` | 文件类型：`0`原文件 `1`转码文件 `-1`由配置获取 | 0 |
| `--json` / `-j` | 输出原始 JSON | 关闭 |

## 注意

- 下载链接为临时签名 URL，有效期 **3 小时**，过期需重新生成
- 下载地址走独立存储端口（如 50001），不是 API 端口
- 拿到链接后用 `curl -o "文件名" "<signatureUrl>"` 下载

## file_id 来源

| 来源步骤 | 说明 |
|----------|------|
| 步骤 3（关键词查询） | 搜索结果中的 `file_id` |
| 步骤 4（语义搜索） | 内容片段关联的 `file_id` |
| 步骤 5（列举文件） | 文件列表中的 `file_id` |
