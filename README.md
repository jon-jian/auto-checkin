# CodeBuddy + Trae 自动签到

在 GitHub Actions 上自动完成 **CodeBuddy (WorkBuddy)** 和 **Trae CN** 的每日签到，无需服务器、无需付费。

## 签到收益

| 平台 | 每日积分 | 说明 |
|------|---------|------|
| CodeBuddy | 100 积分/天 | Buddy 加油站通用积分，连续签到有额外奖励 |
| Trae CN | 100 积分/天 | 签到额外奖励另计（接口返回 `extra_credits`） |

两个平台各自独立签到，互不影响；某一边失败不会影响另一边。

## 原理

通过逆向分析客户端源码，直接用 HTTP API 调用完成签到，无需启动桌面客户端。

- **CodeBuddy**: `POST https://www.codebuddy.cn/v2/billing/meter/daily-checkin`
- **Trae CN**:
  - `POST https://api.trae.cn/trae/api/v2/ug/checkin_credits/status`（查询状态）
  - `POST https://api.trae.cn/trae/api/v2/ug/checkin_credits/claim`（领取积分）

签到脚本纯 Python 标准库实现，GitHub Actions 直接运行，零依赖。

## 部署步骤

### 1. Fork 或创建仓库

将本项目文件推送到你的 GitHub 仓库，目录结构：

```
.
├── .github/workflows/checkin.yml   # GitHub Actions 定时任务
├── checkin.py                       # 签到主脚本
└── README.md
```

### 2. 获取 Token

> **重要**：新版客户端把本地存储的 Token 加密保存，无法直接从本地文件读出明文，
> 需要通过抓包获取传输中的明文 JWT。

**CodeBuddy：**

1. 打开 [Fiddler Classic](https://www.telerik.com/fiddler) 或 [mitmproxy](https://mitmproxy.org/)，开启 HTTPS 解密
2. 打开 WorkBuddy 桌面客户端，随便操作一下
3. 找到发往 `www.codebuddy.cn` 的请求，复制 Request Headers 里 `Authorization: Bearer ` 后面整串

**Trae CN：**

1. 同样开启抓包，打开 Trae CN 客户端
2. 找到发往 `api.trae.cn` 的任意请求（如 `/trae/api/v2/pay/ide_user_pay_status`）
3. 复制 Request Headers 里的整行：

   ```
   authorization: Cloud-IDE-JWT eyJhbGciOiJSUzI1NiIs...
   ```

4. 只保留 `Cloud-IDE-JWT ` 后面的 JWT（脚本也兼容带前缀直接粘贴）

### 3. 配置 GitHub Secrets

在 GitHub 仓库页面：**Settings → Secrets and variables → Actions → New repository secret**

| Secret 名称 | 值 | 必填 |
|-------------|---|------|
| `CODEBUDDY_TOKEN` | CodeBuddy 的 JWT Token | 二选一 |
| `TRAE_TOKEN` | Trae CN 的 Cloud-IDE-JWT Token | 二选一 |
| `SC_KEY` | Server 酱 sendkey | 可选，用于微信推送通知 |
| `WEBHOOK_URL` | 通用 Webhook 地址 | 可选，POST JSON 通知 |

两个 Token 至少配置一个；未配置的平台会在结果里标记为「未配置」并跳过。

### 4. 启用 Actions

- 进入仓库 **Actions** 页面，确认 workflows 已启用
- 手动点击 **Run workflow** 测试一次
- 定时任务每天北京时间 08:00 和 10:00 自动执行

## 定时规则

```yaml
schedule:
  - cron: '0 0 * * *'   # UTC 00:00 = 北京时间 08:00（主签到）
  - cron: '0 2 * * *'   # UTC 02:00 = 北京时间 10:00（兜底补签）
```

GitHub Actions 的 cron 可能有 5-15 分钟延迟，属正常现象。每天跑两次确保签到成功。

## 推送通知

标题固定为一行纯文字（微信通知不支持 emoji，会直接丢掉），直接看两个平台的结果：

```
签到｜CodeBuddy成功  Trae成功     # 都成功（或都已签到）
签到｜CodeBuddy成功  Trae失败     # Trae 失败
签到｜CodeBuddy失败  Trae成功     # CodeBuddy 失败
签到｜CodeBuddy未配置  Trae成功   # CodeBuddy 没有配 Token
```

正文会逐行给出每个平台的明细（积分、已签到、失败原因），Token 临近过期时额外加一行 ⚠️ 提醒。

**仅在以下情况推送通知**：首次签到成功、任一平台失败、Token 过期/即将过期。两个平台今日都已签到的重复执行**不推送**，避免打扰。

## 注意事项

1. **Token 有效期不同**：CodeBuddy 约 30 天；Trae 的 Cloud-IDE-JWT 约 14 天，过期后需重新抓包更新 `TRAE_TOKEN`
2. **签到积分有保质期**（通常 30 天），记得及时使用
3. 脚本是幂等的——今日已签则会跳过，不会重复签到
4. Token 存储在 GitHub Secrets 中，不会泄露
5. Trae 的签到接口对请求头较敏感，缺失 `x-market-user-id`、`x-device-id`、`x-lscbd-aid`、`x-lgw-req-sdk-type` 等头会返回 `code=1001`；脚本已内置这些值，一般无需改动
6. 如签到接口变更，可能需要更新脚本中的 API 端点

## 本地运行

```bash
set CODEBUDDY_TOKEN=你的CodeBuddyToken
set TRAE_TOKEN=你的TraeToken
python checkin.py
```

也可以只设置其中一个 Token 单独测试某个平台。

## 常见问题

**Q: Token 过期了怎么办？**
A: 重新用抓包工具（Fiddler/mitmproxy）从对应客户端获取新 Token，更新 GitHub Secrets 后重跑。Trae Token 请优先关注，它的有效期只有约 14 天。

**Q: 为什么 Trae 返回 1001 认证失败？**
A: 通常是 Token 失效，或请求头不完整。脚本已带上客户端的完整请求头；若仍报 1001，请重新抓取 Token。

**Q: 能不能降级客户端版本来绕过加密？**
A: 不建议。降级后客户端通常会强制更新，且服务端认证逻辑不随之改变，
   旧版仍可能使用加密存储。从抓包获取凭证更可靠。

**Q: 为什么不用本地脚本自动提取 Token？**
A: 客户端加密存储 Token，密钥保存在客户端内部，不在任何明文文件中，纯本地脚本无法解密。

**Q: 怎么收到签到结果通知？**
A: 配置 `SC_KEY`（Server 酱）或 `WEBHOOK_URL`（飞书/钉钉/企微等 Webhook），签到结果会自动推送。

**Q: GitHub Actions 被禁用怎么办？**
A: GitHub 会在仓库 60 天无活动时自动禁用 Actions。定期 push 代码或手动触发 workflow 即可保持活跃。
