# 步骤 1：确认配置

**每次操作前必须执行此步骤。**

## 配置文件位置

```
skills/GetXiaoyuAIToken/assets/config.json
```

AutoXiaoyuAI 不维护独立配置，直接读取 GetXiaoyuAIToken 的配置文件，token 更新后自动生效。

## 配置格式

```json
{
  "platform_url": "https://ai.gdsdxy.edu.cn:30845",
  "token": "<你的token-由GetXiaoyuAIToken自动填入>"
}
```

## 确认流程

1. 读取配置文件，检查 `platform_url` 和 `token` 是否都存在
2. 两者都有 → 继续后续步骤
3. 缺 `platform_url` → 提示用户先运行 GetXiaoyuAIToken skill
4. 缺 `token` → 提示用户先运行 GetXiaoyuAIToken skill 获取 token

## 快速验证 token 有效性

调用 `getUserInfo` 接口（**不要用 `server/version`，该接口无需 token 即可返回 200**）：

```
GET {platform_url}/api/as/user/getUserInfo
Header: Access-Token: {token}
```

- `code: 200` → token 有效
- `code: 401` → token 已失效，需要重新获取
