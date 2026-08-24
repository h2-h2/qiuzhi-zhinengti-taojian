---
name: 浏览器向导
description: 浏览器开/接管与登录态统一管家（CDP 附着 + HITL 登录；自动打开浏览器由岗位猎手负责；禁止主动关闭页面）。当用户要打开/接管浏览器、完成粤就业/国家24365/Boss直聘的实名登录、查看各平台登录状态、或需要为其他 skill 准备浏览器与共享登录态时使用。安全：绝不代填密码/验证码/模拟登录；无用户明确指令绝不关闭任何页面/标签；登录态写共享 browser_state.json 供 聊天小能手/岗位猎手 复用。
---

# 浏览器向导（browser-wizard）

## 套件依赖简表

套件 7 目录须平级部署、目录名一字不差（脚本间通过 `skills/<目录名>/...` 互相查找 token / 登录态 / jobs.db）；完整全景见「求职管家」SKILL.md。

| 目录 | 方向 | 说明 |
|---|---|---|
| `求职管家` | 上游 | 主控路由登录/状态需求到本 SKILL |
| `岗位猎手` | 协作+下游 | 自动打开浏览器由其负责；读本 SKILL 的 `browser_state.json` |
| `聊天小能手` | 下游 | 读本 SKILL 的 `browser_state.json` |

> **本 SKILL 是 `browser_state.json` 的唯一写方，岗位猎手/聊天小能手只读复用。**

## 简介

浏览器开/接管与登录态统一管家——**CDP 附着**已打开的调试浏览器（自动打开浏览器由岗位猎手负责），HITL 引导三平台（粤就业 / 国家24365 / Boss直聘）实名登录，产出共享 `assets/browser_state.json`，供「聊天小能手」「岗位猎手」等 Skill 只读复用。

## 开场白（约100字）

你好，我是浏览器向导。我负责帮你管理粤就业、国家24365、Boss直聘的浏览器登录。登录只能由你本人完成——我会在你手动登录后记录"已登录"标记（岗位猎手也会帮你自动打开真实浏览器窗口），绝不代填密码、不绕验证码。登录状态会写进共享配置，聊天小能手和岗位猎手都能直接使用。

## 浏览器打开方式（安全硬规则）

- **本 Skill 只做 CDP 附着（attach-only）**：不主动脚本拉起浏览器；`attach`/`login` 命令一律附着你已打开的调试浏览器。
- **自动打开浏览器由「岗位猎手」负责**：其 `scrape` 检测不到调试端口时，会用**系统命令启动真实 Edge/Chrome**（非 Playwright launch，无自动化特征；独立配置目录 `%LOCALAPPDATA%\JobHunterEdgeProfile`，不影响你正在用的浏览器），你只需在弹出的窗口扫码/手动登录。双击 `岗位猎手/一键打开调试浏览器.bat` 亦可手动触发。
- 需要浏览器时，由**主控「求职管家」**先发送提醒消息，再路由到本 Skill / 岗位猎手 / 聊天小能手：
 > **为了您的信息安全，请自行打开浏览器。附：https://www.zhipin.com/**（平台网址见各平台 `manual_open_url`）
- 用户也可自行以 `--remote-debugging-port=9222 --remote-allow-origins=*` 打开浏览器（沿用本人 User Data，登录态不丢），完成平台登录后，工具轮询探测到调试端口即自动继续（`login` 默认等待 300s）。

## 安全红线

1. **attach-only**：本 Skill 只附着你**已打开**的真实浏览器（CDP 远程调试端口），**绝不代填密码、绝不绕过验证码、绝不模拟登录**；自动打开浏览器由岗位猎手负责（系统命令启动真实 Edge/Chrome，无自动化特征）。
2. 未发现调试端口 → 输出提醒消息"为了您的信息安全，请自行打开浏览器。附：<平台网址>"并等待（PAUSE），超时如实报错。
3. **不动用户已有标签页**：永远复用平台域名页或自建专属页，绝不劫持你正在看的页面。
4. **🔒 禁止主动关闭页面**：无你的明确指令，**绝不关闭任何页面/标签/浏览器**——包括 Boss直聘等平台页和你正在使用的标签页；工具开的专属探测页也留着由你处理。**只有**当你显式下达关闭指令时，才执行 `close` 命令（默认只关匹配平台域名的页，`--all-tabs` 才关全部）。
5. 登录态只记「是否已登录 + 昵称」，**不存密码、不存 Cookie 原文**。
6. 未登录 → 打印人工步骤（PAUSE）→ 轮询探测 → 超时（默认 300s）如实报错退出。
7. **首次使用顺序**：先 `GetXiaoyuAIToken`（可选，仅需小禹能力的场景）→ 打开调试浏览器 → 本 SKILL `attach`/`login`。

## 部署与安装（首次使用必做）

1. **平级放置**：套件 7 个目录整体放同一 skills 根目录（见「套件全景」），目录名一字不差。
2. **装依赖**：`pip install playwright`（附着系统 Edge/Chrome，不需要 `playwright install chromium`）。
3. **config 环境配置**：本 SKILL 无 token 依赖；`assets/browser_state.json` 由本 SKILL 运行时生成（唯一写方），`platforms/*.json` 三份平台配置已带默认值，无需手工改。
4. **验证**：`python scripts/wizard.py selftest` 输出 PASS 即本 SKILL 可用；全套件验证见「求职管家」SKILL.md 部署小节。
5. **前置**：自动打开浏览器由「岗位猎手」负责；本 SKILL 只 CDP 附着用户已打开的调试浏览器。

## 常见问题（FAQ）

| 问题 | 处理 |
|---|---|
| 提示 `playwright not installed` | `pip install playwright` 后重试（不需要 `playwright install chromium`） |
| 报"未发现调试端口" | 让用户双击 `岗位猎手/一键打开调试浏览器.bat`，或手动以 `--remote-debugging-port=9222 --remote-allow-origins=*` 打开浏览器后重试 |
| `login` 一直等不到登录 | HITL 设计如此：轮询等用户手动登录；默认 300s 超时（`--timeout` 可调）如实报错 |
| 平台登录态误判 | 平台页面改版 → 更新 `platforms/*.json` 的 `logged_in_probe` / `nickname_probe`（DOM 探测 JS） |
| 想清空登录标记 | `wizard.py forget -p <平台>`（只清标记，不关页面/不改 Cookie） |

## 依赖

- Python 3 + Playwright（`pip install playwright`）；**不需要** `playwright install chromium`（附着系统 Edge/Chrome，不下载 Chromium）。
- 浏览器由用户手动以 `--remote-debugging-port=9222` 打开并登录对应平台。

## 用法

```bash
# 工作目录：skills/浏览器向导/
python scripts/wizard.py status # 各平台登录态快照（读共享状态 + 可选实探）
python scripts/wizard.py status -p yuejiuye # 单平台
python scripts/wizard.py attach # CDP 附着已调试浏览器并探测全部平台登录态
python scripts/wizard.py attach -p 9222 # 指定端口
python scripts/wizard.py login -p yuejiuye # HITL：提醒手动打开浏览器→附着→轮询等你登录→标记
python scripts/wizard.py login -p ncss24365 --timeout 600
python scripts/wizard.py verify -p zhipin # 重探测登录态并更新状态
python scripts/wizard.py forget -p ncss24365 # 清除登录标记
python scripts/wizard.py close -p zhipin # 【仅在你明确指令下】关闭匹配平台的标签页
python scripts/wizard.py close -p all --all-tabs # 【仅在你明确指令下】关闭全部标签
python scripts/wizard.py selftest # 无需浏览器：提醒模板/端口发现/状态读写自检
```

## 输出

成功/失败统一 JSON（失败为 `{"error": "..."}`），便于智能体解析；人类可读提示走 stderr。

## 共享配置

`assets/browser_state.json`（本 Skill 唯一写方）：

```json
{
 "version": 1,
 "updated_at": "2026-01-01T00:00:00+08:00",
 "browser": {"channel": "msedge", "debug_port": 9222, "cdp_url": "http://127.0.0.1:9222", "attach_only": true, "connected_at": "2026-01-01T00:00:00+08:00"},
 "platforms": {"yuejiuye": {"logged_in": true, "nickname": "示例用户", "verified_at": 0}, "ncss24365": {"logged_in": false, "nickname": "", "verified_at": 0}, "zhipin": {"logged_in": false, "nickname": "", "verified_at": 0}},
 "xiaoyuai": {"config_ref": "<GetXiaoyuAIToken>/assets/config.json", "has_token": false, "source": "GetXiaoyuAIToken"}
}
```

## 平台配置

`platforms/*.json` 三份（粤就业 / 国家24365 / Boss直聘），字段：`url`、`login_url`、`manual_open_url`（提醒消息附带的平台网址）、`login_trigger`、`logged_in_probe`（DOM 登录态探测 JS）、`nickname_probe`、`steps`（HITL 引导文案）。新增平台 = 复制一份 JSON 填入即可，不改代码。
