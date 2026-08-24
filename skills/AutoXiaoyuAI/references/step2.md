# 步骤 2：搜索/列举知识库

获取目标知识库的 `knowledge_base_id`，为后续步骤确定搜索范围。

**建议在步骤 3/4/5 前先执行此步骤**，除非用户明确说"搜所有知识库"。

## 脚本

```
scripts/search_knowledge_bases.py
```

## 用法

```bash
# 列举我的知识库
python scripts/search_knowledge_bases.py

# 按关键词搜索
python scripts/search_knowledge_bases.py --keyword "作品"

# 列举全部（自动分页）
python scripts/search_knowledge_bases.py --all

# 指定分页
python scripts/search_knowledge_bases.py --page 2 --page-size 50

# 输出原始 JSON
python scripts/search_knowledge_bases.py --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--keyword` / `-k` | 搜索关键词 | 无（列举全部） |
| `--page` / `-p` | 页码 | 1 |
| `--page-size` / `-s` | 每页条数 | 20 |
| `--all` / `-a` | 自动分页获取全部 | 关闭 |
| `--json` | 输出原始 JSON | 关闭 |

## 输出

从结果中获取目标知识库的 `knowledge_base_id`，传递给后续步骤的 `--kb-id` 参数。
