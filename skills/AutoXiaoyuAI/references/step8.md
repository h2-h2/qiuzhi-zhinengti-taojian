# 步骤 8：列举所有可访问的智能体

获取当前用户有访问权限的所有智能体（含自己创建的、共享给本人的、公开的）。

**用于**：确定目标智能体的 `assistant_id` 和 `assistant_type`，为步骤 9 或步骤 10 做准备。

> **关键判别**：拿到智能体列表后，看 `assistant_type` 字段决定走哪个步骤：
> | 类型 | 用 | 说明 |
> |------|----|------|
> | `0` 聊天助手 | **步骤 9** | 聊天模式 |
> | `1` 交互生成类 | **步骤 9** | 聊天模式 |
> | `2` 嵌入第三方 | ❌ | API 不可直接对话 |
> | `3` 工作流 | **步骤 10** | 工作流模式，拿完整 Dify 输出（ECharts/报告等） |
> | `4` 多智能体 | **步骤 9** | 聊天模式，自动路由到子智能体（若路由到 type=3 子智能体只能拿保底，要拿完整结果需直接调 step10） |
>
> 简单记：**type=3 → step10，其他对话场景 → step9**

## 脚本

```
scripts/list_assistants.py
```

## 用法

```bash
# 默认第1页，每页50条（所有类型）
python scripts/list_assistants.py

# 翻页
python scripts/list_assistants.py --page 2 --perpage 20

# 按类型筛选（单类型）
python scripts/list_assistants.py --type 0          # 只看聊天助手
python scripts/list_assistants.py --type 3          # 只看工作流

# 多类型筛选（重复传参）
python scripts/list_assistants.py --type 0 --type 3 # 聊天助手 + 工作流

# 速记：API 可直接对话的类型（0/1/3，排除嵌入第三方）
python scripts/list_assistants.py --chatable

# 自动翻页拉取全部
python scripts/list_assistants.py --all

# 输出原始 JSON
python scripts/list_assistants.py --json
```

## 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--page` / `-p` | 页码 | 1 |
| `--perpage` / `-P` | 每页条数（注意是 `perpage` 不是 `pageSize`） | 50 |
| `--type` / `-t` | 智能体类型筛选，可多次传入。详见下表 | 不限 |
| `--chatable` / `-c` | 等价于 `--type 0 --type 1 --type 3 --type 4`（API 可直接对话的类型，排除嵌入第三方） | 关闭 |
| `--all` / `-a` | 自动翻页获取全部 | 关闭 |
| `--json` / `-j` | 输出原始 JSON | 关闭 |

### `--type` 类型取值

| 值 | 含义 | API 可直接对话？ |
|----|------|-----------------|
| `0` | 聊天助手 | ✅ |
| `1` | 交互生成类助手 | ✅ |
| `2` | 嵌入第三方应用 | ❌ 需要第三方应用本身实现，API 不可直接对话 |
| `3` | 工作流 | ✅ |
| `4` | 多智能体（通过问题分类器路由给子智能体的编排型） | ✅ |

## 输出

- 表格：序号、类型、名称、创建者、状态（已发布/未发布、是否公开、是否置顶）、问题数、`assistant_id`
- 列表：每个智能体的简介与标签
- **⚠️ 警告标记**：若筛出 `type=2`（嵌入第三方），在简介里会标注"API 不可直接对话"

从结果中获取目标智能体的 `assistant_id`，传递给步骤 9（与智能体对话）。

## 说明

- 此接口返回的是**当前用户可见的所有智能体**（含自己创建 + 共享 + 公开），覆盖面比"我创建的"更广，适合查找要对话的目标
- 若只要自己创建的，请改用 `GET /api/app/at/api/v1/assistants/my`（本 skill 暂未封装该变体）
- `total` 字段是平台统计总数，实际可见数可能略少（部分智能体已发布但当前用户无权限）
- `--type` 多值通过 query string 重复参数传递（`?assistant_type=0&assistant_type=3`），服务端用 Go gin 框架，**不支持逗号分隔、也不支持 `assistant_type[]=` 数组括号语法**

## 与步骤 9（与智能体对话）的衔接

- 选 `--chatable` 可以预先过滤掉 API 不能直接对话的智能体
- 拿到目标智能体后，将 `assistant_id` 传给步骤 9 的 `--assistant-id` 参数
