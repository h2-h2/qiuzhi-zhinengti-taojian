---
name: GetXiaoyuAIToken
description: Use this skill when the user wants to get a login token from the XiaoyuAI (小禹AI中台) platform, or mentions "小禹AI token", "小禹AI中台 token", "XiaoyuAI token", "获取登录 token", "asset platform login". Opens the campus unified authentication (CAS) login page in a visible browser, waits for the user to log in with campus credentials, and extracts the token from localStorage. Platform address is fixed to the campus deployment.
---

# GetXiaoyuAIToken

从小禹AI中台（XiaoyuAI）获取登录后的 token。

## 用途

本技能用于从小禹AI中台获取用户登录后的认证 token，并持久化到配置文件供其他 skill（如 AutoXiaoyuAI）复用。流程为：自动弹出浏览器 → 用户手动登录 → 脚本自动提取 token → 写入配置文件。

## 依赖

- **Python 3** + **Playwright**（`pip install playwright`）
- **不需要** `playwright install chromium`。脚本自动检测系统已装的 Chrome → Edge → 回退 Chromium。
- 通过执行 Python 脚本实现，可迁移到任何支持执行 shell 命令的智能体平台（OpenClaw、QClaw 等）。

## 工作流程

1. 运行 Python 脚本，弹出浏览器打开**校内统一认证(CAS)**登录页面（地址已固定）。
2. 等待用户使用校园账号登录，CAS 自动跳转到小禹AI中台。
3. 脚本自动提取 token，写入配置文件 `assets/config.json`，输出 JSON 结果。
4. 将 token 返回给用户。
5. 询问用户是否开启 token 自动续期（每一小时请求一次接口保持有效）。

## 固定配置（校内部署）

本 skill 已预设校内固定地址，**无需用户输入平台地址**：

| 项目 | 值 |
|------|------|
| 小禹AI中台 API 地址 | `https://ai.gdsdxy.edu.cn:30845` |
| 校内统一认证(CAS)登录地址 | `https://rz3.gdsdxy.edu.cn/cas/login?service=https%3A%2F%2Fai.gdsdxy.edu.cn%3A30845%2Fasset%2F` |

> 如需迁移到其他环境，修改 `scripts/get_token.py` 顶部的 `DEFAULT_PLATFORM_URL` 和 `DEFAULT_CAS_LOGIN_URL` 即可。

## 步骤 1. 运行脚本获取 token

执行脚本（工作目录为 skill 根目录 `skills/GetXiaoyuAIToken/`）：

```bash
python scripts/get_token.py
```

脚本会：
1. 以 **headed 模式** 启动浏览器（优先 Chrome > Edge > Chromium），打开**校内统一认证(CAS)**登录页
2. 自动忽略 HTTPS 证书错误（校内服务可能使用自签名证书）
3. 在终端打印提示，等待用户使用校园账号完成 CAS 登录
4. CAS 认证成功后自动跳转到小禹AI中台，轮询 localStorage 中的 token（每 2 秒检查一次，最多等待 5 分钟）
5. 检测到 token 后，**自动写入配置文件** `assets/config.json`
6. 获取 loginInfo 等附加信息，输出 JSON 结果并关闭浏览器

## 步骤 2. 解析输出并同步配置

脚本成功时输出 JSON（包含 `config_path` 字段）：

```json
{
  "token": "<你的token-由GetXiaoyuAIToken自动填入>",
  "config_path": "skills/GetXiaoyuAIToken/assets/config.json",
  "loginInfo": { "user_name": "admin", ... },
  "userInfo": { ... },
  "shareId": "xxx",
  "nick_name": "admin"
}
```

失败时输出：

```json
{"error": "错误描述"}
```

配置文件 `assets/config.json` 的内容为：

```json
{
  "platform_url": "https://ai.gdsdxy.edu.cn:30845",
  "token": "<你的token-由GetXiaoyuAIToken自动填入>"
}
```

**其他依赖小禹AI token的skill直接读取此配置文件获取 platform_url 和 token，无需各自维护配置。**

### Token 过期重新获取时的同步操作

当 token 过期需要重新获取时，脚本会自动覆盖 `assets/config.json` 中的 token。但**定时任务中的 token 需要手动同步更新**（如有同步任务时）：

1. 脚本获取新 token 后，自动写入 `assets/config.json`
2. 如果存在自动续期的定时任务，需要用新 token 更新定时任务中的命令
3. ⚠️ **这一步很容易被忽略！获取 token 后务必检查并更新定时任务。**

### QwenPaw 平台

```bash
# 查看现有续期任务
qwenpaw cron list --agent-id default

# 删除旧任务
qwenpaw cron delete <job_id> --agent-id default

# 用新 token 重新创建（type 必须用 agent，不能用 text，否则不会真正执行 curl）
qwenpaw cron create --agent-id default --type agent --schedule-type cron --name "小禹AI Token自动续期" --cron "0 */1 * * *" --channel console --target-user default --target-session default --text "请立即执行以下命令续期小禹AI中台 token（不要解释，直接执行，执行后告诉我返回的code是200还是401）：curl --compressed --location --globoff \"{platform_url}/api/as/file/publicSearch\" --header \"Access-Token: {new_token}\" --header \"Content-Type: application/json\" -X POST -d \"{\\\"secondKeyword\\\":[{\\\"keyword\\\":\\\"tokenkeepalive\\\",\\\"key\\\":\\\"abc123\\\"}],\\\"fileType\\\":[\\\"0\\\",\\\"1\\\",\\\"2\\\",\\\"3\\\",\\\"4\\\"],\\\"sort\\\":0,\\\"page\\\":1,\\\"pageSize\\\":1,\\\"lParentIds\\\":[],\\\"isPrecise\\\":1,\\\"onlyknowledgeBase\\\":true,\\\"newWords\\\":[\\\"tokenkeepalive\\\"]}\"" --timeout 60
```

### OpenClaw 等龙虾平台

```bash
# 用 openclaw cron add 创建续期任务
openclaw cron add \
  --name "小禹AI Token自动续期" \
  --cron "0 */1 * * *" \
  --tz "Asia/Shanghai" \
  --session isolated \
  --message "续期小禹AI token，执行以下 curl 命令，如果返回 code 401 则告诉我 token 已过期需要重新登录：curl --compressed --location --globoff \"{platform_url}/api/as/file/publicSearch\" --header \"Access-Token: {new_token}\" --header \"Content-Type: application/json\" -X POST -d '{\"secondKeyword\":[{\"keyword\":\"tokenkeepalive\",\"key\":\"abc123\"}],\"fileType\":[\"0\",\"1\",\"2\",\"3\",\"4\"],\"sort\":0,\"page\":1,\"pageSize\":1,\"lParentIds\":[],\"isPrecise\":1,\"onlyknowledgeBase\":true,\"newWords\":[\"tokenkeepalive\"]}'"
```

> **注意：** `{platform_url}` 和 `{new_token}` 需替换为实际值。每次重新获取 token 后，必须**删除旧任务并重新创建**以更新 token。

## 步骤 3. 询问是否开启自动续期

token 获取成功后，**询问用户**：`"是否需要开启 token 自动续期？（每一小时自动请求一次接口保持 token 有效）"`

### 用户选择开启自动续期

**续期接口（必须用会写操作日志的业务接口）：**

⚠️ **不要用 `getUserInfo` 或 `server/version`！** 这些接口不会写操作日志，不会刷新 token 过期时间。必须用会产生操作日志的业务接口（如 `publicSearch`）。

```
POST {platform_url}/api/as/file/publicSearch
Header: Access-Token: {token}
Header: Content-Type: application/json
Body: {"secondKeyword":[{"keyword":"tokenkeepalive","key":"abc123"}],"fileType":["0","1","2","3","4"],"sort":0,"page":1,"pageSize":1,"lParentIds":[],"isPrecise":1,"onlyknowledgeBase":true,"newWords":["tokenkeepalive"]}
```

用 `pageSize:1` + 不可能匹配的关键词 `tokenkeepalive`，最小化开销但会产生操作日志以保持 token 有效。

**判断逻辑：**

- 返回 `code: 200` → token 有效，续期成功
- 返回 `code: 401` → token 已失效，需要重新执行步骤 2 获取新 token

**续期方式（根据平台能力选一种）：**

1. **平台定时任务**：使用平台内置的定时任务功能，设置每一小时执行一次续期接口请求
2. **系统定时任务**：
   - Linux/macOS: `crontab -e` 添加 `0 */1 * * * curl --compressed --location --globoff "{platform_url}/api/as/file/publicSearch" --header "Access-Token: {token}" --header "Content-Type: application/json" -X POST -d '{"secondKeyword":[{"keyword":"tokenkeepalive","key":"abc123"}],"fileType":["0","1","2","3","4"],"sort":0,"page":1,"pageSize":1,"lParentIds":[],"isPrecise":1,"onlyknowledgeBase":true,"newWords":["tokenkeepalive"]}'`
   - Windows: 使用 Task Scheduler 创建基本任务，触发器为每 1小时，操作为启动程序 `curl`

如果续期接口返回 401，说明 token 已过期无法续期，需要提示用户重新登录获取 token。

### 用户选择不开启

直接结束，返回 token。

## 故障排除

| 问题 | 原因 | 解决方式 |
|------|------|----------|
| `playwright not installed` | Python 环境缺少 Playwright | 执行 `pip install playwright` |
| `等待超时` | 用户未在 5 分钟内完成登录 | 重新运行脚本 |
| 浏览器未弹出 | 系统无图形界面 | 需要有桌面环境才能 headed 模式运行 |
| token 续期返回 401 | token 已过期 | 重新执行步骤 2，脚本自动更新配置文件，记得同步定时任务 |
| 其他 skill 读不到 token | 配置文件未同步 | 确认 `assets/config.json` 中有 `token` 字段 |

## 目录结构

```text
skills/GetXiaoyuAIToken/
  SKILL.md                              # 本文件
  scripts/
    get_token.py                        # 核心脚本：启动浏览器、等待登录、提取 token、写入配置
  assets/
    config.json                         # 运行时配置（自动生成，含 platform_url 和 token）
    templates/
      openclaw_agent_config.yaml        # 跨平台部署参考配置
  examples/
    config.example.json                 # 配置文件示例
```
