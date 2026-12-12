"""死号清理 bot —— 单文件、独立进程（按窗口结算）。

每月检查一次，结算最近 WINDOW_MONTHS 个完整自然月（默认 2 个月，结束于
上一个完整月）。窗口内总有效消息 < MIN_MESSAGES（默认 30）且互动人数
< MIN_INTERACTIONS（默认 3）→ 直接踢出。互动人数 = 该成员在窗口内回复/
@过的人 + 回复/@过 Ta 的人，去重后的不同人类成员数；bot 和系统消息不算。

入群晚于窗口结束、或距窗口结束不足 JOIN_PROTECT_DAYS 天的人本轮豁免
（保护期以窗口结束时刻为基准，延迟结算/重试不会把新成员卷进来）。

为什么按完整窗口而不是每天查「本月发言」：自然月计数每月 1 日归零，每天
查会在月初把所有人误杀。用最近几个完整自然月的数据，完整、公平，也符合
「每月检查一次」的用法。

计数直接来自频道历史，不在本地持续计数：bot 重启/停机不影响结果，也不
需要提前跑一个月攒数据。代价是必须有读取消息历史的权限——bot 看不到或
读不了的频道不计入，日志会列出来。回复引用如果解析不到原作者（例如引用
已被删除或超出窗口），这次互动不计；这是已知的保守偏差。

Discord 开发者后台（**必须新建独立应用**，同一 token 不能同时开两个
网关连接，会和现有 bot 互踢下线）：
  1. New Application → Bot，复制新 token；
  2. Bot → Privileged Gateway Intents → 打开 SERVER MEMBERS INTENT；
  3. OAuth2 → URL Generator：scopes 勾 bot，权限勾 View Channels、
     Read Message History、Kick Members、Manage Threads（读私密归档线程）、
     View Audit Log（校验月底后的身份组变动；配置了身份组时真实清理
     必需，预览可缺）；
     要日志频道再加 Send Messages；
  4. 邀请进服务器，并把机器人角色拖到所有要清理的身份组上方。

环境变量：
  CLEANER_BOT_TOKEN       必需。独立应用的 bot token；不要复用现有 NAI bot
                          的 DISCORD_BOT_TOKEN（两个网关连接会互踢）
  DISCORD_GUILD_ID        必需。只服务这一个服务器
  CLEAN_ROLE_IDS          要清理的身份组 ID，逗号分隔；留空 = 除豁免外所有人
  EXEMPT_ROLE_IDS         豁免身份组 ID，逗号分隔（管理 / 版主 / 贡献者…）
  MIN_MESSAGES            窗口内总有效消息少于此数才清理，默认 30
  MIN_INTERACTIONS        窗口内互动人数少于此数才清理，默认 3
  WINDOW_MONTHS           结算窗口包含几个完整自然月，默认 2（取值 1-12）
  JOIN_PROTECT_DAYS       入群不足这么多天豁免，默认 7
  PURGE_DAY               每月几号之后执行结算，默认 1（取值 1-28）
  CHECK_HOURS             每隔多少小时检查一次是否该结算，默认 6
  DRY_RUN                 1 = 只打日志不踢（默认）；0 = 真正踢人
  CLEANER_DB              状态文件路径，默认 cleaner.sqlite
  CLEANER_LOG_CHANNEL_ID  可选；每轮结算结果发到这个频道
  ALLOW_PARTIAL_COVERAGE  0 = 有频道无权限读取、或无法校验角色变动就中止
                          （默认，fail-closed）；1 = 仍按可见范围结算（确认
                          盲区可接受再用）。频道读取报错（HTTP 错误）可能是
                          瞬态的，始终中止并下轮重试，不受此项影响
  HTTPS_PROXY             可选；Discord 网关走代理时设置（同 bot.py）

口径：
  - 统计区间是最近 WINDOW_MONTHS 个完整自然月，结束于上一个完整月，按
    运行机器的本地时区；
  - 有效消息 = 普通发言、回复、斜杠/上下文菜单命令调用；bot、系统消息
    不算；
  - 互动 = 双向的回复 + @提及，只算当前仍在服务器里的非 bot 成员，或
    窗口内发过有效消息、能证明当时在群里的人；转发不算回复；同线程/
    同频道发言不算互动；引用解析不到原作者时这次互动不计（保守偏差）；
  - 清理条件：窗口总有效消息 < MIN_MESSAGES 且 互动人数 < MIN_INTERACTIONS；
  - bot、服主、管理员、豁免身份组永远不清理；
  - 真实清理只针对最近一个完整窗口；更早的漏结算窗口只出报告、不踢人
    （避免拿过期数据 + 窗口结束后的角色变动误伤）；补算按标记顺序，每个
    检查周期处理一个窗口；
  - 窗口结束后才被加进清理组、或才被移出豁免组的人，本轮豁免（读
    View Audit Log；配置了身份组时真实清理缺权限则 fail-closed）；
  - 配置的身份组 ID 在服务器里已不存在时按盲区处理（可能是身份组被
    删除/重建），默认 fail-closed，避免用过期配置误踢；
  - 默认 fail-closed：有频道无权限读取、或无法校验角色变动时，本轮中止
    （不踢人、不记标记，下轮重试）；ALLOW_PARTIAL_COVERAGE=1 可显式放行
    这些已知盲区。频道读取报错（HTTP 错误）可能是瞬态的，始终中止并
    下轮重试，不按部分覆盖结算；
  - 整个窗口 0 条人类消息（例如所有人都不说话，或历史被清空）按无操作
    结算：推进标记、不踢人，避免状态机永久卡死。这是安全取舍：宁可少
    清理一个窗口，也不按空历史误踢；成员删光自己的消息可借此跳过一个月
    （低危，接受；改成 fail-closed 会让 bot 被这类成员永久卡死）；
  - 入群保护以窗口结束时刻为基准：窗口结束前已满 JOIN_PROTECT_DAYS 天才
    参与判定，入群晚于窗口结束的一律豁免；
  - 私密线程：有 Manage Threads 时扫描归档私密线程；活动线程用
    Guild.active_threads 补齐（含 bot 可见的私密活动线程）；仍看不到的
    按盲区 fail-closed；
  - 层级不低于清理对象、或踢出时被权限拒绝的，属永久跳过：记日志/报告，
    不阻塞本轮结算；只有瞬态 HTTP 错误才保留标记、下轮重试；
  - 历史是可变的：有管理权限的人删除消息会降低计数和互动数，判定不是
    审计记录；
  - 退群重进会刷新 joined_at，可反复重置保护期（低危，接受）；
  - DRY_RUN 与真实结算各自记标记：先看一轮 dry-run，改成 0 后同一个目标
    窗口会真正执行。

运行：
  python3 cleaner_bot.py
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import sqlite3
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import discord

log = logging.getLogger("cleaner")

START_DELAY = 60.0       # 启动后延迟首查，等网关与成员缓存就绪
ACTION_INTERVAL = 1.0    # 连续踢人之间的间隔，避免触发速率限制
CHUNK_TIMEOUT = 60.0     # 成员列表拉取上限，防止 GUILD_MEMBERS_CHUNK 卡死
COUNTED_TYPES = {
    discord.MessageType.default,      # 普通发言
    discord.MessageType.reply,        # 回复也是正常发言，type 19
    discord.MessageType.chat_input_command,     # 斜杠命令调用，type 20
    discord.MessageType.context_menu_command,   # 上下文菜单命令，type 23
}


def parse_ids(raw: str | None) -> set[int]:
    if not raw:
        return set()
    ids: set[int] = set()
    for part in raw.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            raise SystemExit(f"身份组 ID 不是数字：{part!r}") from None
    return ids


_TRUE_FLAGS = {"1", "true", "yes", "on"}
_FALSE_FLAGS = {"0", "false", "no", "off"}


def _env_flag(name: str, default: bool) -> bool:
    """空值按默认值；只接受 1/0、true/false、yes/no、on/off，其他拼写报错。"""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in _TRUE_FLAGS:
        return True
    if value in _FALSE_FLAGS:
        return False
    raise SystemExit(
        f"{name} 取值无法识别：{raw!r}（用 1/0、true/false、yes/no、on/off）")


@dataclass(frozen=True)
class Config:
    token: str
    guild_id: int
    clean_role_ids: set[int]
    exempt_role_ids: set[int]
    min_messages: int
    min_interactions: int
    window_months: int
    join_protect_days: float
    purge_day: int
    check_hours: float
    dry_run: bool
    db_path: str
    log_channel_id: int | None
    allow_partial_coverage: bool = False

    @classmethod
    def from_env(cls) -> Config:
        token = os.environ.get("CLEANER_BOT_TOKEN", "").strip()
        if not token:
            raise SystemExit(
                "CLEANER_BOT_TOKEN 未设置（新建独立应用后填 bot token；"
                "不要复用现有 bot 的 DISCORD_BOT_TOKEN）")
        guild_raw = os.environ.get("DISCORD_GUILD_ID", "").strip()
        if not guild_raw.isdigit():
            raise SystemExit("DISCORD_GUILD_ID 未设置或不是数字（服务器 ID）")
        try:
            min_messages = int(os.environ.get("MIN_MESSAGES", "30"))
            min_interactions = int(os.environ.get("MIN_INTERACTIONS", "3"))
            window_months = int(os.environ.get("WINDOW_MONTHS", "2"))
            purge_day = int(os.environ.get("PURGE_DAY", "1"))
            join_protect_days = float(
                os.environ.get("JOIN_PROTECT_DAYS", "7"))
            check_hours = float(os.environ.get("CHECK_HOURS", "6"))
        except ValueError:
            raise SystemExit("MIN_MESSAGES / MIN_INTERACTIONS / WINDOW_MONTHS / "
                             "PURGE_DAY / JOIN_PROTECT_DAYS / CHECK_HOURS "
                             "必须是数字") from None
        if min_messages < 1:
            raise SystemExit("MIN_MESSAGES 必须 >= 1")
        if min_interactions < 1:
            raise SystemExit("MIN_INTERACTIONS 必须 >= 1")
        if not 1 <= window_months <= 12:
            raise SystemExit("WINDOW_MONTHS 必须在 1-12 之间")
        if not 1 <= purge_day <= 28:
            raise SystemExit("PURGE_DAY 必须在 1-28 之间")
        if not (math.isfinite(join_protect_days)
                and math.isfinite(check_hours)):
            raise SystemExit("JOIN_PROTECT_DAYS / CHECK_HOURS 必须是有限数字")
        if join_protect_days < 0 or check_hours <= 0:
            raise SystemExit("JOIN_PROTECT_DAYS 必须 >= 0，CHECK_HOURS 必须 > 0")
        log_raw = os.environ.get("CLEANER_LOG_CHANNEL_ID", "").strip()
        if log_raw and not log_raw.isdigit():
            raise SystemExit("CLEANER_LOG_CHANNEL_ID 不是数字（频道 ID）")
        return cls(
            token=token,
            guild_id=int(guild_raw),
            clean_role_ids=parse_ids(os.environ.get("CLEAN_ROLE_IDS")),
            exempt_role_ids=parse_ids(os.environ.get("EXEMPT_ROLE_IDS")),
            min_messages=min_messages,
            min_interactions=min_interactions,
            window_months=window_months,
            join_protect_days=join_protect_days,
            purge_day=purge_day,
            check_hours=check_hours,
            db_path=os.environ.get("CLEANER_DB", "cleaner.sqlite"),
            log_channel_id=int(log_raw) if log_raw else None,
            dry_run=_env_flag("DRY_RUN", True),
            allow_partial_coverage=_env_flag(
                "ALLOW_PARTIAL_COVERAGE", False),
        )


class StateStore:
    """只存结算标记的小状态库：previewed_window / purged_window。"""

    def __init__(self, path: str) -> None:
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS meta(
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        self._db.commit()

    def get(self, key: str) -> str | None:
        row = self._db.execute(
            "SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set(self, key: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value))
        self._db.commit()

    def close(self) -> None:
        self._db.close()


def previous_month(day: date) -> date:
    first = day.replace(day=1)
    return (first - timedelta(days=1)).replace(day=1)


def _next_month(month: date) -> date:
    return (month.replace(day=1) + timedelta(days=32)).replace(day=1)


def _parse_month(label: str) -> date | None:
    try:
        return datetime.strptime(label, "%Y-%m").date()
    except ValueError:
        return None


def month_range(month: date) -> tuple[datetime, datetime]:
    """返回该自然月的 [起, 止) 本地 naive 边界。

    naive datetime 交给 discord.py 时按运行机器的本地时区解释（库内部用
    .timestamp()），有夏令时切换的月份也能落在正确的本地 0 点。
    """
    start = datetime(month.year, month.month, 1)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def _shift_month(month: date, delta: int) -> date:
    """按自然月平移，返回每月 1 号。"""
    index = month.year * 12 + (month.month - 1) + delta
    return date(index // 12, index % 12 + 1, 1)


def window_range(
    target: date, months: int,
) -> tuple[datetime, datetime, date]:
    """返回结束于 target 月的 months 个完整月的 [起, 止) 和起始月。"""
    start_month = _shift_month(target, -(months - 1))
    start = datetime(start_month.year, start_month.month, 1)
    end = month_range(target)[1]
    return start, end, start_month


def should_clean(
    *,
    message_count: int,
    interaction_count: int,
    joined_days_before_end: float | None,
    is_bot: bool,
    is_owner: bool,
    is_admin: bool,
    role_ids: set[int],
    clean_role_ids: set[int],
    exempt_role_ids: set[int],
    min_messages: int,
    min_interactions: int,
    join_protect_days: float,
) -> bool:
    """是否达到清理条件。纯函数，便于单测。

    清理 = 窗口总消息 < min_messages 且 互动人数 < min_interactions。
    joined_days_before_end = 入群时刻到窗口结束时刻的天数；负数表示在
    窗口结束后才入群（必然豁免）。
    """
    if is_bot or is_owner or is_admin:
        return False
    if exempt_role_ids & role_ids:
        return False
    if clean_role_ids and not (clean_role_ids & role_ids):
        return False
    if (joined_days_before_end is None
            or joined_days_before_end < join_protect_days):
        return False
    if message_count >= min_messages or interaction_count >= min_interactions:
        return False
    return True


@dataclass
class ScanStats:
    channels: int = 0           # 成功读取的频道/线程数
    messages: int = 0           # 计入的发言条数
    pairs: int = 0              # 去重后的互动关系对数
    skipped: list[str] = field(default_factory=list)   # 无权限，未计入
    failed: list[str] = field(default_factory=list)    # 读取报错


def _can_read(channel: discord.abc.GuildChannel,
              me: discord.Member) -> bool:
    perms = channel.permissions_for(me)
    return perms.view_channel and perms.read_message_history


async def scan_window(
    guild: discord.Guild,
    start: datetime,
    end: datetime,
) -> tuple[dict[int, int], dict[int, set[int]], ScanStats]:
    """统计 [start, end) 内的消息数，以及回复/@提及形成的互动关系。"""
    stats = ScanStats()
    counts: dict[int, int] = {}
    interactions: dict[int, set[int]] = {}
    message_authors: dict[int, tuple[int, bool]] = {}
    pending_replies: list[tuple[int, int]] = []

    def add_edge(a: int, b: int) -> None:
        if a == b:
            return
        partners = interactions.setdefault(a, set())
        if b in partners:
            return
        partners.add(b)
        interactions.setdefault(b, set()).add(a)
        stats.pairs += 1

    active_threads = list(guild.threads)
    try:
        active_threads.extend(await guild.active_threads())
    except discord.HTTPException as exc:
        stats.failed.append("活动线程列表")
        log.warning("拉取活动线程失败：%s", exc)

    channels = (list(guild.text_channels)
                + list(guild.voice_channels)
                + list(guild.stage_channels)
                + active_threads)
    forums = list(guild.forums)
    for parent in list(guild.text_channels) + forums:
        if not _can_read(parent, guild.me):
            if isinstance(parent, discord.ForumChannel):
                stats.skipped.append(f"#{parent.name}({parent.id})")
            continue
        try:
            async for thread in parent.archived_threads(limit=None):
                channels.append(thread)
        except discord.HTTPException as exc:
            stats.failed.append(f"#{parent.name}({parent.id}) 归档线程")
            log.warning("列出 #%s 的归档线程失败：%s", parent.name, exc)

    private_blind = False
    for channel in guild.text_channels:
        if not _can_read(channel, guild.me):
            continue
        if not channel.permissions_for(guild.me).manage_threads:
            private_blind = True
            continue
        try:
            async for thread in channel.archived_threads(
                    limit=None, private=True):
                channels.append(thread)
        except discord.HTTPException as exc:
            stats.failed.append(f"#{channel.name}({channel.id}) 私密归档线程")
            log.warning("列出 #%s 的私密归档线程失败：%s",
                        channel.name, exc)
    if private_blind:
        stats.skipped.append("私密归档线程（需要 Manage Threads）")

    # 去重：线程可能在快照之间刚好归档，同时出现在活动列表和归档列表里。
    unique: list[discord.abc.GuildChannel] = []
    seen_ids: set[int] = set()
    for channel in channels:
        if channel.id in seen_ids:
            continue
        seen_ids.add(channel.id)
        unique.append(channel)
    channels = unique

    for channel in channels:
        if not _can_read(channel, guild.me):
            stats.skipped.append(f"#{channel.name}({channel.id})")
            continue
        try:
            async for message in channel.history(
                    limit=None, after=start, before=end,
                    oldest_first=True):
                uid = message.author.id
                is_bot = message.author.bot
                message_authors[message.id] = (uid, is_bot)
                if is_bot or message.type not in COUNTED_TYPES:
                    continue
                counts[uid] = counts.get(uid, 0) + 1
                stats.messages += 1
                for mentioned in message.mentions:
                    if not mentioned.bot:
                        add_edge(uid, mentioned.id)
                ref = getattr(message, "reference", None)
                if ref is None:
                    continue
                ref_type = getattr(ref, "type", None)
                if (ref_type is not None
                        and ref_type is not discord.MessageReferenceType.reply):
                    continue
                resolved = getattr(ref, "resolved", None)
                ref_author = getattr(resolved, "author", None)
                if ref_author is not None:
                    if not ref_author.bot:
                        add_edge(uid, ref_author.id)
                    continue
                ref_id = getattr(ref, "message_id", None)
                if ref_id is not None:
                    pending_replies.append((uid, ref_id))
        except discord.HTTPException as exc:
            stats.failed.append(f"#{channel.name}({channel.id})")
            log.warning("读取 #%s 的历史失败：%s", channel.name, exc)
        else:
            stats.channels += 1

    # 引用的消息可能在稍后才被扫描到：全部扫完后按消息 ID 回填作者。
    for uid, ref_id in pending_replies:
        target = message_authors.get(ref_id)
        if target is None:
            continue
        author_id, is_bot = target
        if not is_bot:
            add_edge(uid, author_id)

    return counts, interactions, stats


async def role_change_exemptions(
    guild: discord.Guild,
    cfg: Config,
    end: datetime,
) -> set[int] | None:
    """目标月结束后身份组变动（进清理组/出豁免组）的成员 ID。

    None = 无法校验（缺少 View Audit Log 或审计日志读取失败）。
    """
    if not guild.me.guild_permissions.view_audit_log:
        return None
    exempt: set[int] = set()
    try:
        async for entry in guild.audit_logs(
                limit=None, after=end, oldest_first=True,
                action=discord.AuditLogAction.member_role_update):
            target_id = getattr(entry.target, "id", None)
            if target_id is None:
                continue
            added = {role.id for role in
                     (getattr(entry.changes.after, "roles", None) or [])}
            removed = {role.id for role in
                       (getattr(entry.changes.before, "roles", None) or [])}
            if (added & cfg.clean_role_ids
                    or removed & cfg.exempt_role_ids):
                exempt.add(target_id)
    except discord.HTTPException as exc:
        log.warning("读取审计日志失败：%s", exc)
        return None
    return exempt


async def apply_purge(
    guild: discord.Guild,
    cfg: Config,
    counts: dict[int, int],
    interactions: dict[int, set[int]],
    members: list[discord.Member],
    label: str,
    end: datetime,
    role_exempts: set[int],
    report_only: bool,
) -> tuple[list[tuple[discord.Member, int, int]], int, int]:
    """返回（名单, 瞬态失败数, 永久跳过数）。

    瞬态失败保留标记、下轮重试；层级/权限类永久跳过不阻塞结算。
    """
    end_ts = end.timestamp()
    cleaned: list[tuple[discord.Member, int, int]] = []
    failed = 0
    unreachable = 0
    me = guild.me
    current_member_ids = {m.id for m in members if not m.bot}
    # 窗口内发过有效消息的人，即使结算前退群/被踢，也证明当时在服务器里。
    valid_partner_ids = current_member_ids | set(counts)
    for member in sorted(members, key=lambda m: m.id):
        joined_days_before_end = None
        if member.joined_at is not None:
            joined_days_before_end = (
                end_ts - member.joined_at.timestamp()) / 86400
        count = counts.get(member.id, 0)
        partners = interactions.get(member.id)
        interaction_count = (
            len(partners & valid_partner_ids) if partners else 0)
        if member.id in role_exempts:
            log.info("跳过 %s(%s)：窗口结束后身份组有变动",
                     member, member.id)
            continue
        if not should_clean(
                message_count=count,
                interaction_count=interaction_count,
                joined_days_before_end=joined_days_before_end,
                is_bot=member.bot,
                is_owner=member.id == guild.owner_id,
                is_admin=member.guild_permissions.administrator,
                role_ids={role.id for role in member.roles},
                clean_role_ids=cfg.clean_role_ids,
                exempt_role_ids=cfg.exempt_role_ids,
                min_messages=cfg.min_messages,
                min_interactions=cfg.min_interactions,
                join_protect_days=cfg.join_protect_days):
            continue
        if me is not None and member.top_role.position >= me.top_role.position:
            log.warning("跳过 %s(%s)：身份组不低于机器人角色（永久）",
                        member, member.id)
            unreachable += 1
            continue
        if cfg.dry_run or report_only:
            tag = "DRY-RUN" if cfg.dry_run else "补结算-仅报告"
            log.info("[%s] %s：将踢出 %s(%s)，窗口发言 %d 条、互动 %d 人",
                     tag, label, member, member.id, count, interaction_count)
            cleaned.append((member, count, interaction_count))
            continue
        try:
            await member.kick(
                reason=f"{label} 窗口发言 {count} 条、互动 "
                       f"{interaction_count} 人，少于 {cfg.min_messages} 条且 "
                       f"少于 {cfg.min_interactions} 人（自动清理）")
        except discord.Forbidden as exc:
            log.warning("踢出 %s(%s) 被拒（权限/层级，永久）：%s",
                        member, member.id, exc)
            unreachable += 1
            continue
        except discord.NotFound:
            log.info("%s(%s) 已不在服务器，跳过", member, member.id)
            continue
        except discord.HTTPException as exc:
            log.warning("踢出 %s(%s) 失败（瞬态，下轮重试）：%s",
                        member, member.id, exc)
            failed += 1
            continue
        log.info("已踢出 %s(%s)：%s 窗口发言 %d 条、互动 %d 人",
                 member, member.id, label, count, interaction_count)
        cleaned.append((member, count, interaction_count))
        await asyncio.sleep(ACTION_INTERVAL)
    return cleaned, failed, unreachable


def _safe_name(name: str) -> str:
    """压掉换行/连续空白并放进行内代码：不渲染 Markdown，也不生成链接。"""
    flat = " ".join(name.split()).replace("`", "'")
    return f"`{flat}`"


def _channel_list(names: list[str], limit: int = 10) -> str:
    shown = "、".join(_safe_name(name) for name in names[:limit])
    more = f" 等 {len(names)} 个" if len(names) > limit else ""
    return f"{len(names)} 个：{shown}{more}"


def _msg_len(text: str) -> int:
    """Discord 按 UTF-16 码元计长；emoji 占 2 个，不能只看 len()。"""
    return len(text.encode("utf-16-le")) // 2


def _split_lines(lines: list[str], limit: int = 1900) -> list[str]:
    """把报告按行切成不超过 Discord 消息上限的若干段。"""
    chunks: list[str] = []
    current = ""
    for line in lines:
        if _msg_len(line) > limit:
            lo, hi = 0, len(line)
            while lo < hi:  # 二分找 UTF-16 计长下能留下的最长前缀
                mid = (lo + hi + 1) // 2
                if _msg_len(line[:mid]) <= limit - 1:
                    lo = mid
                else:
                    hi = mid - 1
            line = line[:lo] + "…"
        candidate = line if not current else current + "\n" + line
        if _msg_len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks or [""]


async def _send_log(
    guild: discord.Guild,
    cfg: Config,
    lines: list[str],
) -> None:
    if cfg.log_channel_id is None:
        return
    channel = guild.get_channel(cfg.log_channel_id)
    if channel is None or not hasattr(channel, "send"):
        log.warning("日志频道 %s 不存在或不可发送消息", cfg.log_channel_id)
        return
    for chunk in _split_lines(lines):
        try:
            await channel.send(
                chunk, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            log.warning("日志频道发送失败：%s", exc)


async def report(
    guild: discord.Guild,
    cfg: Config,
    label: str,
    stats: ScanStats,
    cleaned: list[tuple[discord.Member, int, int]],
    failed: int,
    unreachable: int,
    report_only: bool,
) -> None:
    if cfg.log_channel_id is None:
        return
    tag = ("（补结算·仅报告）" if report_only
           else ("（DRY-RUN）" if cfg.dry_run else ""))
    if stats.messages == 0:
        verb = "未踢出"
    elif report_only:
        verb = "本应踢出"
    elif cfg.dry_run:
        verb = "将踢出"
    else:
        verb = "已踢出"
    lines = [
        f"🧹 {label} 活跃结算{tag}",
        f"扫描 {stats.channels} 个频道/线程、{stats.messages} 条有效消息、"
        f"{stats.pairs} 对互动；少于 {cfg.min_messages} 条且互动少于 "
        f"{cfg.min_interactions} 人：{verb} {len(cleaned)} 人",
    ]
    if stats.skipped:
        lines.append(f"无权限读取、未计入：{_channel_list(stats.skipped)}")
    if stats.failed:
        lines.append(f"读取失败：{_channel_list(stats.failed)}")
    if failed:
        lines.append(f"踢出失败（下一轮重试）：{failed} 人")
    if unreachable:
        lines.append(f"无法处理（权限/层级，已跳过）：{unreachable} 人")
    if stats.messages == 0:
        lines.append("- 本窗口未统计到人类消息，未踢人")
    for member, count, interaction_count in cleaned[:30]:
        lines.append(f"- {_safe_name(member.display_name)}"
                     f"（{member.id}）发言 {count} 条 / 互动 "
                     f"{interaction_count} 人")
    if len(cleaned) > 30:
        lines.append(f"- ……其余 {len(cleaned) - 30} 人")
    if not cleaned and not failed and not unreachable:
        lines.append("- 本轮无人需要清理")
    await _send_log(guild, cfg, lines)


async def purge_once(
    guild: discord.Guild,
    cfg: Config,
    store: StateStore,
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> None:
    """该结算就结算一次。today/now 仅测试用。"""
    now = now or datetime.now(timezone.utc)
    today = today or now.astimezone().date()
    if today.day < cfg.purge_day:
        return
    latest = previous_month(today)
    latest_label = f"{latest.year}-{latest.month:02d}"
    marker = "previewed_window" if cfg.dry_run else "purged_window"
    last = store.get(marker)
    if last is None:
        target = latest
    else:
        parsed = _parse_month(last)
        if parsed is None:
            log.warning("结算标记 %r 无法解析，按最近完整月处理", last)
            target = latest
        else:
            try:
                target = _next_month(parsed)
            except (ValueError, OverflowError):
                log.warning("结算标记 %r 超出可处理范围，按最近完整月处理",
                            last)
                target = latest
    if target > latest:
        return  # 已经结算到最近的完整月
    target_label = f"{target.year}-{target.month:02d}"
    report_only = target < latest
    start, end, start_month = window_range(target, cfg.window_months)
    window_label = (target_label if cfg.window_months == 1 else
                    f"{start_month.year}-{start_month.month:02d} ~ "
                    f"{target_label}")
    if report_only:
        behind = ((latest.year - target.year) * 12
                  + latest.month - target.month)
        log.info("补结算 %s（窗口 %s，仅报告、不踢人；最近完整月 %s，"
                 "落后 %d 个月）",
                 target_label, window_label, latest_label, behind)

    try:
        members = await asyncio.wait_for(
            guild.chunk(), timeout=CHUNK_TIMEOUT)
    except discord.ClientException as exc:
        log.error("成员列表不可用（%s）：检查 SERVER MEMBERS INTENT", exc)
        return
    except (discord.HTTPException, asyncio.TimeoutError) as exc:
        log.error("成员列表拉取失败，本轮跳过：%s", exc)
        return

    expected = getattr(guild, "member_count", None)
    if (not members or expected is None
            or len(members) != expected):
        log.error("成员列表不完整（%d/%s），本轮跳过（避免按残缺名单结算）",
                  len(members or ()), expected)
        return
    if guild.me is None:
        log.error("机器人成员信息不可用，本轮跳过")
        return

    log.info("开始结算 %s（%s ~ %s）", window_label,
             start.date(), end.date())
    counts, interactions, stats = await scan_window(guild, start, end)
    log.info("扫描完成：%d 个频道/线程、%d 条消息、%d 对互动；"
             "跳过 %d、失败 %d",
             stats.channels, stats.messages, stats.pairs,
             len(stats.skipped), len(stats.failed))
    if stats.skipped:
        log.warning("无权限读取、未计入的频道：%s",
                    "、".join(stats.skipped))
    if stats.failed:
        log.warning("读取失败的频道：%s", "、".join(stats.failed))
    if stats.channels == 0 or stats.failed:
        log.warning("结算中止（不踢人、不记标记），下轮检查重试")
        return
    if cfg.clean_role_ids or cfg.exempt_role_ids:
        missing = sorted(
            rid for rid in (cfg.clean_role_ids | cfg.exempt_role_ids)
            if guild.get_role(rid) is None)
        if missing:
            names = "、".join(str(rid) for rid in missing)
            log.warning("配置的身份组不存在：%s", names)
            stats.skipped.append(f"配置的身份组不存在：{names}")
    if stats.skipped and not cfg.allow_partial_coverage:
        log.warning("有 %d 个频道/校验项无权限，默认 fail-closed 中止；"
                    "确认盲区可接受后设置 ALLOW_PARTIAL_COVERAGE=1",
                    len(stats.skipped))
        return
    if stats.messages == 0:
        log.warning("%s 统计到 0 条人类消息：按无操作结算并推进标记（未踢人）",
                    window_label)
        try:
            await report(guild, cfg, window_label, stats, [], 0, 0,
                         report_only)
        except Exception:
            log.exception("日志频道报告失败（不影响结算标记）")
        store.set(marker, target_label)
        return

    role_exempts: set[int] = set()
    if cfg.clean_role_ids or cfg.exempt_role_ids:
        fetched = await role_change_exemptions(guild, cfg, end)
        if fetched is None:
            if not cfg.dry_run and not report_only:
                stats.skipped.append("身份组变动校验（需要 View Audit Log）")
                if not cfg.allow_partial_coverage:
                    log.warning("无法校验窗口结束后的身份组变动，"
                                "默认 fail-closed 中止")
                    return
            log.warning("无法读取审计日志，跳过月底后的身份组变动校验")
        else:
            role_exempts = fetched
    if (not cfg.dry_run and not report_only
            and not guild.me.guild_permissions.kick_members):
        log.error("缺少 Kick Members 权限，结算中止")
        return

    cleaned, failed, unreachable = await apply_purge(
        guild, cfg, counts, interactions, members, window_label, end,
        role_exempts, report_only)
    verb = "本应踢出" if report_only else (
        "将踢出" if cfg.dry_run else "已踢出")
    log.info("%s 结算完成：%s %d 人，踢出失败 %d 人，永久跳过 %d 人",
             window_label, verb, len(cleaned), failed, unreachable)
    try:
        await report(guild, cfg, window_label, stats, cleaned, failed,
                     unreachable, report_only)
    except Exception:
        log.exception("日志频道报告失败（不影响结算标记）")
    if failed and not cfg.dry_run and not report_only:
        log.warning("有 %d 人踢出失败（瞬态），不记结算标记，下轮重试",
                    failed)
        return
    store.set(marker, target_label)


async def check_loop(client: discord.Client, cfg: Config,
                     store: StateStore) -> None:
    await asyncio.sleep(START_DELAY)
    while not client.is_closed():
        if not client.is_ready():
            await asyncio.sleep(60)
            continue
        guild = client.get_guild(cfg.guild_id)
        if guild is None:
            log.error("找不到服务器 %s：确认 bot 已加入且 "
                      "DISCORD_GUILD_ID 正确", cfg.guild_id)
        else:
            try:
                await purge_once(guild, cfg, store)
            except Exception:
                log.exception("结算失败，下轮重试")
        await asyncio.sleep(cfg.check_hours * 3600)


def build_client(cfg: Config) -> discord.Client:
    intents = discord.Intents.none()
    intents.guilds = True
    intents.members = True  # 必需：完整成员列表、joined_at、身份组

    client = discord.Client(
        intents=intents, proxy=os.environ.get("HTTPS_PROXY") or None)

    @client.event
    async def on_ready() -> None:
        log.info("已登录：%s | 服务器 %s | 每月 %d 号结算最近 %d 个月 | "
                 "窗口消息 < %d 且互动 < %d 人 | 入群保护 %g 天 | "
                 "清理组 %s | 豁免组 %s | %s",
                 client.user, cfg.guild_id, cfg.purge_day,
                 cfg.window_months, cfg.min_messages, cfg.min_interactions,
                 cfg.join_protect_days,
                 sorted(cfg.clean_role_ids) or "全部",
                 sorted(cfg.exempt_role_ids) or "无",
                 "DRY-RUN（不踢人）" if cfg.dry_run else "真实踢人")

    return client


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = Config.from_env()
    store = StateStore(cfg.db_path)
    client = build_client(cfg)
    check_task = asyncio.create_task(check_loop(client, cfg, store))
    try:
        async with client:
            await client.start(cfg.token)
    except discord.PrivilegedIntentsRequired:
        raise SystemExit(
            "登录被拒：开发者后台 Bot → Privileged Gateway Intents → "
            "打开 SERVER MEMBERS INTENT") from None
    finally:
        check_task.cancel()
        with suppress(asyncio.CancelledError):
            await check_task
        store.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
