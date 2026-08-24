# 步骤 4：语义搜索内容片段

基于向量检索/语义搜索在知识库中查找文件的内容片段，返回匹配的文本及来源信息。

**强烈建议先执行步骤 2 确定目标知识库**，默认搜全库容易出噪声。仅在用户明确说"搜所有知识库"时才不传 `--kb-id`。

## 脚本

```
scripts/search_content.py
```

## 用法

```bash
# 最简用法（默认混合检索+重排序）
python scripts/search_content.py --query "智能体访问方式"

# 限定知识库（推荐）
python scripts/search_content.py --query "智能体访问方式" --kb-id <知识库ID>

# 关键词检索（不依赖嵌入模型）
python scripts/search_content.py --query "发票" --search-type 3

# 向量检索
python scripts/search_content.py --query "报告" --search-type 2

# 关闭重排序
python scripts/search_content.py --query "发票" --no-rerank

# 返回更多内容片段
python scripts/search_content.py --query "发票" --top-n 10

# 设分数阈值过滤低质量结果
python scripts/search_content.py --query "发票" --score-threshold 0.5

# 限定某个文件内查找
python scripts/search_content.py --query "发票" --file-id <文件ID> --kb-id <ID>

# 多知识库搜索
python scripts/search_content.py --query "发票" --kb-id <ID1> <ID2>

# 输出原始 JSON
python scripts/search_content.py --query "发票" --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--query` / `-q` | **必填** 检索关键字（自然语言） | - |
| `--kb-id` / `-K` | 知识库 ID，可传多个 | 所有可见知识库 |
| `--search-type` | `0`默认 `1`混合检索 `2`向量检索 `3`关键词检索 | 1 |
| `--no-rerank` | 关闭重排序 | 关闭（默认开启） |
| `--rerank-model-id` | 重排序模型 ID | `default_model_id_reranker` |
| `--top-n` / `-n` | 返回内容片段数 | 5 |
| `--score-threshold` | 分数阈值 [0,1)，低于此值的结果被过滤 | 0.5 |
| `--fulltext-ratio` | 混合检索时全文检索占比 | 0.5 |
| `--file-id` | 限定文件搜索范围（需同时传 `--kb-id`） | 无 |
| `--json` | 输出原始 JSON | 关闭 |

## 调参建议

- 想找更多内容 → 加大 `--top-n`（如 10、20）
- 结果不够准 → 提高 `--score-threshold`（如 0.6）
- 找不到/结果太少 → 降低 `--score-threshold`（如 0.3 或 0 不过滤），同时加大 `--top-n`
- 加大 `--top-n` 结果没变多 → 可能是阈值太高过滤掉了，降低阈值
- 向量/混合检索无结果 → 知识库可能没有嵌入模型，改用 `--search-type 3` 关键词检索
- 结果排序不够好 → 确认没传 `--no-rerank`，重排序默认开启能提升质量
- 全库搜索噪声大 → **先列举知识库筛选目标库**，用 `--kb-id` 指定

## 注意

向量检索（search_type=2）和混合检索（search_type=1）需要知识库已配置嵌入模型。关键词检索（search_type=3）不依赖嵌入模型。

## 输出

返回匹配的内容片段及 `file_id`，可用于步骤 6 生成下载链接。
