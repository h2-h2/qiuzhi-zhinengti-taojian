# 步骤 5：列举知识库文件

列举知识库或文件夹内的文件，支持递归钻取子目录。

**建议先执行步骤 2 确定目标知识库**，拿到 `knowledge_base_id` 作为 `--parent-id` 传入。

## 脚本

```
scripts/list_files.py
```

## 用法

```bash
# 列举知识库顶层内容
python scripts/list_files.py --parent-id <知识库ID>

# 列举文件夹内容（递归钻取）
python scripts/list_files.py --parent-id <文件夹ID>

# 按更新时间倒序排列
python scripts/list_files.py --parent-id <ID> --sort-by lastTime,0

# 输出原始 JSON
python scripts/list_files.py --parent-id <ID> --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--parent-id` / `-i` | **必填** 知识库 ID 或文件夹 ID | - |
| `--sort-by` / `-s` | 排序规则：`name`/`lastTime`/`filesize`，可加 `,0` 倒序 `,1` 正序 | `name` |
| `--json` / `-j` | 输出原始 JSON | 关闭 |

## 递归浏览

- 传知识库 ID → 看顶层文件
- 传文件夹 ID → 钻取子目录（输出中 📁 标记为文件夹）
- 文件夹 ID 可继续作为 `--parent-id` 传入，逐层钻取

## 输出

从结果中获取目标文件的 `file_id`，可用于步骤 6 生成下载链接。
