# discord-cleaner-bot

Discord 不活跃成员清理 bot：每月检查一次，结算最近 `WINDOW_MONTHS` 个完整自然月（默认 2 个月，结束于上一个完整月）。窗口内总有效消息少于 `MIN_MESSAGES`（默认 30）**且**互动人数少于 `MIN_INTERACTIONS`（默认 3）就踢出。单文件、独立进程，支持身份组筛选、入群保护、dry-run、日志频道、漏窗口补算和 fail-closed 覆盖检查。

## 规则

- 统计窗口是最近 `WINDOW_MONTHS` 个完整自然月，结束于上一个完整月；按运行机器的本地时区。12 月结算默认看 10/1–11/30。
- 有效消息 = 普通发言、回复、斜杠命令调用、上下文菜单命令调用；bot 和系统消息不算。
- 互动人数 = 窗口内该成员**回复/@过的人 + 回复/@过 Ta 的人**，去重后的不同人类成员数（只算当前仍在服务器里的非 bot 成员，或窗口内发过有效消息、能证明当时在群里的人；转发不算回复）。同线程/同频道发言不算互动；引用解析不到原作者时这次互动不计（保守偏差）。
- 清理条件：窗口总有效消息 `< MIN_MESSAGES` **且** 互动人数 `< MIN_INTERACTIONS`；任一达到阈值就保留。
- 只清理 `CLEAN_ROLE_IDS` 里的成员；留空 = 除豁免外所有人。
- bot、服主、管理员、`EXEMPT_ROLE_IDS` 成员永远不清理。
- 窗口结束前入群不足 `JOIN_PROTECT_DAYS` 天，或窗口结束后才入群 → 本轮豁免。
- 真实清理只针对**最近一个完整窗口**；更早的漏结算窗口只出报告、不踢人。
- 整个窗口 0 条人类消息 → 按无操作结算，推进标记、不踢人（避免状态机永久卡死）。
- 窗口结束后才被加进清理组、或才被移出豁免组的人，本轮豁免（需 View Audit Log）。
- 配置的身份组 ID 在服务器里已不存在 → 按盲区 fail-closed，避免过期配置误踢。

## 快速开始

要求：Python 3.11+，一个**独立**的 Discord 应用（不要复用其他 bot 的 token，两个网关连接会互踢）。

```bash
pip install -r requirements.txt

export CLEANER_BOT_TOKEN='...'
export DISCORD_GUILD_ID='...'
export CLEAN_ROLE_IDS='...'
export EXEMPT_ROLE_IDS='...'
export CLEANER_LOG_CHANNEL_ID='...'
export MIN_MESSAGES=30
export MIN_INTERACTIONS=3
export WINDOW_MONTHS=2
export DRY_RUN=1

python3 cleaner_bot.py
```

首次保持 `DRY_RUN=1`，看日志频道/控制台报告；确认名单后改 `DRY_RUN=0`，同一个目标窗口会用真实标记再执行一次（预览和真实标记分开）。

> 如果你是从旧版单月规则迁移过来，注意 `MIN_MESSAGES` 现在表示**两月窗口总消息**，默认 30；旧配置里的 `MIN_MESSAGES=10` 会变得非常激进，请改成 30。新版结算标记已改名，旧版单月标记会被忽略，升级后第一轮会按两月窗口重新结算最近一个窗口；想先看名单就保持 `DRY_RUN=1`。

## Discord 应用设置

1. 开发者后台 **New Application → Bot**，复制 token；打开 **SERVER MEMBERS INTENT**。
2. OAuth2 → URL Generator：scopes 勾 `bot`，权限勾：
   - `View Channels`
   - `Read Message History`
   - `Kick Members`
   - `Manage Threads`（读私密归档线程；不给会按盲区 fail-closed）
   - `View Audit Log`（配置了身份组且真实清理时必需）
   - 日志频道再加 `Send Messages`
3. 邀请进服务器，把机器人角色拖到所有要清理的身份组**上方**。
4. `CLEANER_LOG_CHANNEL_ID` 要用**文本频道或线程**；分类/论坛频道不能直接 send，报告会只告警不发送。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `CLEANER_BOT_TOKEN` | 必填 | 独立应用的 bot token |
| `DISCORD_GUILD_ID` | 必填 | 只服务这一个服务器 |
| `CLEAN_ROLE_IDS` | 空 | 要清理的身份组 ID，逗号分隔；空 = 除豁免外所有人 |
| `EXEMPT_ROLE_IDS` | 空 | 豁免身份组 ID，逗号分隔 |
| `MIN_MESSAGES` | `30` | 窗口内总有效消息少于这个数才清理 |
| `MIN_INTERACTIONS` | `3` | 窗口内互动人数少于这个数才清理 |
| `WINDOW_MONTHS` | `2` | 结算窗口包含几个完整自然月，1–12 |
| `JOIN_PROTECT_DAYS` | `7` | 入群保护天数 |
| `PURGE_DAY` | `1` | 每月几号后执行结算，1–28 |
| `CHECK_HOURS` | `6` | 每隔多少小时检查一次 |
| `DRY_RUN` | `1` | `1` = 只预览；`0` = 真踢 |
| `CLEANER_LOG_CHANNEL_ID` | 空 | 可选；结算结果发到这个文本频道/线程 |
| `CLEANER_DB` | `cleaner.sqlite` | 状态库路径 |
| `ALLOW_PARTIAL_COVERAGE` | `0` | `1` = 放行已知盲区（无权限频道、私密线程、缺角色、审计不可用） |
| `HTTPS_PROXY` | 空 | 可选；Discord 网关走代理时设置 |

布尔 flag 只认 `1/0、true/false、yes/no、on/off`；其他拼写会直接启动报错，避免 `DRY_RUN=ture` 静默切成真实踢人。

## 安全/覆盖行为

- 默认 fail-closed：读不到频道、私密归档线程、缺配置角色、审计不可用 → 不踢、不记标记、下轮重试。
- 结算前校验 `chunk()` 返回的成员数是否等于 `guild.member_count`；残缺缓存直接中止，不按残缺名单踢人。
- `ALLOW_PARTIAL_COVERAGE=1` 只放行**已知盲区**；频道读取报错（HTTP 错误）可能是瞬态的，始终中止重试，避免把某频道按 0 计后误踢。
- 层级不够、踢出被 `Forbidden`、成员已 `NotFound` → 永久跳过，不阻塞本轮标记。
- 瞬态踢出失败 → 保留标记，下轮重试；已踢掉的人不会重复踢。
- 报告发送失败、频道不可 send、内容超长都不会阻塞结算标记；报告按 UTF-16 码元切成 ≤1900/段。
- 成员名/频道名用行内代码包裹，关闭所有 mention。
- 活动线程用 `Guild.active_threads()` 补齐，所有频道按 ID 全局去重。

## 测试

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

当前 83 项测试通过。

## 已知取舍（Low）

1. **0 消息窗口无操作结算**：成员删光自己的消息可以让窗口 0 条、跳过一次清理。保留原因：改成 fail-closed 后同一成员可让 bot 永久卡死（历史不可回填、标记永不推进），比少清一个窗口更糟；报告会明确写出“本窗口未统计到人类消息，未踢人”。
2. **互动是双向的**：一个从不发言、但被 3 个不同的人回复/@过的人会保留。这是“社交仍然存在”的口径；如果你只想算 Ta 主动回复/@别人，需要改成单向。
3. **窗口外的旧回复可能不计互动**：回复引用已被删除或不在窗口内、且解析不到原作者时，这次互动不计入；属于保守偏差。
4. **退群重进刷新保护期**：每次退群重进都会刷新 `joined_at`，可反复获得 7 天保护期；未做 first-seen 持久化，避免误判“窗口内不在服务器”的人。
5. **历史可变**：有管理权限的人删消息会降低消息数和互动数，判定不是审计记录。
6. **角色存在性检查到踢人之间有竞态**：需要 Manage Roles 内鬼 + 卡点删除配置的豁免组；检查前删除会被 fail-closed 拦住。
7. **永久坏频道会阻塞结算**：读报错始终中止重试，需要修复/移除该频道，不会静默按部分覆盖结算。
8. **结算前已离开的无发言伙伴不计**：某人只在窗口内被 @/被回复、自己没发过消息，且在结算前退群或被上一轮踢掉，这层互动无法证明 Ta 当时在群里，因此不再计入；极端情况下可能让边缘成员在重试或旧标记重结算时被清。
9. **成员数校验有瞬时竞态**：`chunk()` 快照与 `member_count` 采样之间正好有人加入/退出时，本轮会按“名单不完整”中止，下一轮再试；只会延迟结算，不会误踢。

## systemd 示例

`/etc/discord-cleaner-bot.env`（权限 `600`，只放环境变量）：

```ini
CLEANER_BOT_TOKEN=...
DISCORD_GUILD_ID=...
CLEAN_ROLE_IDS=...
EXEMPT_ROLE_IDS=...
CLEANER_LOG_CHANNEL_ID=...
MIN_MESSAGES=30
MIN_INTERACTIONS=3
WINDOW_MONTHS=2
DRY_RUN=1
```

`/etc/systemd/system/discord-cleaner-bot.service`：

```ini
[Unit]
Description=Discord inactive member cleaner
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/discord-cleaner-bot
EnvironmentFile=/etc/discord-cleaner-bot.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 /opt/discord-cleaner-bot/cleaner_bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now discord-cleaner-bot
journalctl -u discord-cleaner-bot -f
```

## 密钥

token 只放环境变量，不要写进任何文件提交。本仓库是公开的，`.env` 和 `cleaner.sqlite*` 已在 `.gitignore` 中忽略。
