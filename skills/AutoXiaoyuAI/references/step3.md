# 步骤 3：关键词查询文件

根据关键词在知识库中模糊或精准查询文件，支持按文件类型过滤、排序、限定知识库范围。

**建议先执行步骤 2 确定目标知识库**，用 `--kb-id` 缩小范围，除非用户明确说搜全部。

## 脚本

```
scripts/search_files.py
```

## 用法

```bash
# 最简用法（模糊查询，搜全部知识库）
python scripts/search_files.py --keyword "获奖 PDF"

# 精准查询（整词匹配）
python scripts/search_files.py --keyword "获奖" --precise

# 只查文档类型
python scripts/search_files.py --keyword "PDF" --file-type 2

# 限定某个知识库
python scripts/search_files.py --keyword "发票" --kb-id <知识库ID>

# 多个知识库
python scripts/search_files.py --keyword "报告" --kb-id <ID1> <ID2>

# 按上传时间倒序
python scripts/search_files.py --keyword "报告" --sort 1

# 分页
python scripts/search_files.py --keyword "报告" --page 2 --page-size 50

# 输出原始 JSON
python scripts/search_files.py --keyword "报告" --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--keyword` / `-k` | **必填** 搜索关键词 | - |
| `--precise` | 精准模式（整词匹配） | 关闭（模糊模式） |
| `--file-type` / `-t` | 文件类型过滤，可多选：`0`其他 `1`图片 `2`文档 `3`音频 `4`视频 | 全部 |
| `--sort` | 排序：`0`默认 `1`上传时间↓ `2`上传时间↑ `3`文件大小↓ `4`文件大小↑ | 0 |
| `--kb-id` / `-K` | 知识库 ID，可传多个 | 全部知识库 |
| `--page` / `-p` | 页码 | 1 |
| `--page-size` / `-s` | 每页条数 | 20 |
| `--json` | 输出原始 JSON | 关闭 |

## 调参建议

- 想找特定类型文件 → 用 `--file-type` 过滤，如文档传 `2`
- 模糊查询结果太多/太杂 → 加 `--precise` 缩小范围
- 结果太少 → 换关键词组合，或去掉 `--kb-id` 扩大范围
- 结果太多/太少 → 用 `--page` 和 `--page-size` 控制分页

## 输出

从结果中获取目标文件的 `file_id`，可用于步骤 6 生成下载链接。
