"""cleaner_bot 纯逻辑测试：窗口结算判定、状态存储、扫描/互动流程。"""
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

import cleaner_bot as cb

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 11)


def _args(**over):
    kw = dict(
        message_count=29,
        interaction_count=2,
        joined_days_before_end=30.0,
        is_bot=False,
        is_owner=False,
        is_admin=False,
        role_ids={10},
        clean_role_ids={10},
        exempt_role_ids=set(),
        min_messages=30,
        min_interactions=3,
        join_protect_days=7,
    )
    kw.update(over)
    return kw


def test_below_both_thresholds_is_cleaned():
    assert cb.should_clean(**_args(message_count=29,
                                   interaction_count=2)) is True


def test_message_threshold_is_safe():
    assert cb.should_clean(**_args(message_count=30,
                                   interaction_count=2)) is False


def test_interaction_threshold_is_safe():
    assert cb.should_clean(**_args(message_count=29,
                                   interaction_count=3)) is False


def test_both_thresholds_safe():
    assert cb.should_clean(**_args(message_count=30,
                                   interaction_count=3)) is False


def test_zero_messages_is_cleaned():
    assert cb.should_clean(**_args(message_count=0,
                                   interaction_count=0)) is True


def test_incoming_interaction_without_messages_is_safe():
    # 自己没发言、但被 3 个不同的人回复/@过：仍算有互动
    assert cb.should_clean(**_args(message_count=0,
                                   interaction_count=3)) is False


def test_join_protection_uses_window_end():
    assert cb.should_clean(**_args(joined_days_before_end=6.9)) is False
    assert cb.should_clean(**_args(joined_days_before_end=7.0)) is True
    # 窗口结束后才入群：负数，必然豁免
    assert cb.should_clean(
        **_args(joined_days_before_end=-1.0)) is False


def test_unknown_join_time_protected():
    assert cb.should_clean(**_args(joined_days_before_end=None)) is False


def test_exempt_role_protects():
    assert cb.should_clean(
        **_args(role_ids={10, 55}, exempt_role_ids={55})) is False


def test_target_role_required():
    assert cb.should_clean(
        **_args(role_ids={20}, clean_role_ids={10})) is False


def test_empty_target_roles_means_everyone():
    assert cb.should_clean(**_args(clean_role_ids=set())) is True


def test_bot_owner_admin_protected():
    assert cb.should_clean(**_args(is_bot=True)) is False
    assert cb.should_clean(**_args(is_owner=True)) is False
    assert cb.should_clean(**_args(is_admin=True)) is False


def test_previous_month():
    assert cb.previous_month(date(2026, 12, 11)) == date(2026, 11, 1)
    assert cb.previous_month(date(2026, 1, 1)) == date(2025, 12, 1)
    assert cb.previous_month(date(2026, 3, 1)) == date(2026, 2, 1)


def test_month_range_is_naive_local():
    start, end = cb.month_range(date(2026, 11, 1))
    assert (start.year, start.month, start.day) == (2026, 11, 1)
    assert (end.year, end.month, end.day) == (2026, 12, 1)
    assert start.tzinfo is None and end.tzinfo is None


def test_shift_month():
    assert cb._shift_month(date(2026, 11, 1), -1) == date(2026, 10, 1)
    assert cb._shift_month(date(2026, 1, 1), -1) == date(2025, 12, 1)
    assert cb._shift_month(date(2026, 12, 1), 1) == date(2027, 1, 1)


def test_window_range():
    start, end, start_month = cb.window_range(date(2026, 11, 1), 2)
    assert (start.year, start.month, start.day) == (2026, 10, 1)
    assert (end.year, end.month, end.day) == (2026, 12, 1)
    assert start_month == date(2026, 10, 1)

    start, end, start_month = cb.window_range(date(2026, 11, 1), 1)
    assert (start.year, start.month, start.day) == (2026, 11, 1)
    assert (end.year, end.month, end.day) == (2026, 12, 1)
    assert start_month == date(2026, 11, 1)

    start, end, start_month = cb.window_range(date(2026, 11, 1), 12)
    assert (start.year, start.month, start.day) == (2025, 12, 1)
    assert (end.year, end.month, end.day) == (2026, 12, 1)
    assert start_month == date(2025, 12, 1)


def test_state_store_roundtrip(tmp_path):
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        assert store.get("purged_window") is None
        store.set("purged_window", "2026-11")
        assert store.get("purged_window") == "2026-11"
        store.set("purged_window", "2026-12")
        assert store.get("purged_window") == "2026-12"
    finally:
        store.close()


def _base_env(monkeypatch):
    for key in ("MIN_MESSAGES", "MIN_INTERACTIONS", "WINDOW_MONTHS",
                "PURGE_DAY", "JOIN_PROTECT_DAYS", "CHECK_HOURS", "DRY_RUN",
                "CLEANER_DB", "CLEANER_LOG_CHANNEL_ID",
                "ALLOW_PARTIAL_COVERAGE", "CLEAN_ROLE_IDS",
                "EXEMPT_ROLE_IDS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CLEANER_BOT_TOKEN", "x")
    monkeypatch.setenv("DISCORD_GUILD_ID", "42")


def test_config_requires_dedicated_token(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.delenv("CLEANER_BOT_TOKEN")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "legacy-main-bot-token")
    with pytest.raises(SystemExit):
        cb.Config.from_env()


def test_config_defaults(monkeypatch):
    _base_env(monkeypatch)
    cfg = cb.Config.from_env()
    assert cfg.token == "x"
    assert cfg.min_messages == 30
    assert cfg.min_interactions == 3
    assert cfg.window_months == 2
    assert cfg.join_protect_days == 7.0
    assert cfg.purge_day == 1
    assert cfg.dry_run is True
    assert cfg.allow_partial_coverage is False


def test_config_flags_ignore_empty_and_honor_truthy(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ALLOW_PARTIAL_COVERAGE", "")
    monkeypatch.setenv("DRY_RUN", "")
    cfg = cb.Config.from_env()
    assert cfg.allow_partial_coverage is False
    assert cfg.dry_run is True

    monkeypatch.setenv("ALLOW_PARTIAL_COVERAGE", "1")
    monkeypatch.setenv("DRY_RUN", "0")
    cfg = cb.Config.from_env()
    assert cfg.allow_partial_coverage is True
    assert cfg.dry_run is False


@pytest.mark.parametrize("value,expected", [
    ("1", True), ("0", False),
    ("true", True), ("false", False),
    ("yes", True), ("no", False),
    ("on", True), ("off", False),
    (" TRUE ", True), (" off ", False),
])
def test_env_flag_accepts_documented_spellings(monkeypatch, value, expected):
    monkeypatch.setenv("TEST_FLAG", value)
    # 默认值故意取反，证明结果来自解析而不是默认
    assert cb._env_flag("TEST_FLAG", not expected) is expected


@pytest.mark.parametrize("key,value", [
    ("JOIN_PROTECT_DAYS", "nan"),
    ("CHECK_HOURS", "nan"),
    ("PURGE_DAY", "29"),
    ("MIN_MESSAGES", "0"),
    ("MIN_INTERACTIONS", "0"),
    ("WINDOW_MONTHS", "0"),
    ("WINDOW_MONTHS", "13"),
    ("DRY_RUN", "ture"),
    ("ALLOW_PARTIAL_COVERAGE", "enable"),
])
def test_config_rejects_bad_values(monkeypatch, key, value):
    _base_env(monkeypatch)
    monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit):
        cb.Config.from_env()


def test_safe_name_flattens_and_wraps_in_code():
    out = cb._safe_name("evil\n@everyone *x* `y` https://x")
    assert "\n" not in out
    assert out.startswith("`evil @everyone")
    assert out.endswith("`")
    assert "`y`" not in out  # 内部反引号替换掉，避免破坏行内代码


def test_split_lines_respects_limit():
    lines = [f"- u{i} " + "x" * 100 for i in range(40)]
    chunks = cb._split_lines(lines, limit=200)
    assert all(chunk and len(chunk) <= 200 for chunk in chunks)
    # 单行超限时截断，仍不超频道消息上限
    long_chunk = cb._split_lines(["x" * 2500], limit=1900)
    assert len(long_chunk) == 1
    assert len(long_chunk[0]) <= 1900
    assert long_chunk[0].endswith("…")


def test_split_lines_counts_utf16_units():
    # 1200 个 emoji 的 len() 只有 1200，但 Discord 计 2400 码元
    line = "😀" * 1200
    chunks = cb._split_lines([line], limit=1900)
    assert len(chunks) == 1
    assert cb._msg_len(chunks[0]) <= 1900
    assert chunks[0].endswith("…")


class _Role:
    def __init__(self, rid, pos=1):
        self.id, self.position = rid, pos


class _Perms:
    def __init__(self, readable=True, manage_threads=True):
        self.view_channel = readable
        self.read_message_history = readable
        self.manage_threads = manage_threads


class _MemberPerms:
    def __init__(self, *, administrator=False, view_audit_log=True,
                 kick_members=True):
        self.administrator = administrator
        self.view_audit_log = view_audit_log
        self.kick_members = kick_members


class _Author:
    def __init__(self, uid, bot=False):
        self.id, self.bot = uid, bot


class _Ref:
    def __init__(self, author_id=None, *, bot=False, message_id=None,
                 resolved=True, ref_type=None, resolved_type=None):
        self.type = (cb.discord.MessageReferenceType.reply
                     if ref_type is None else ref_type)
        if resolved and author_id is not None:
            self.resolved = type("R", (), {
                "author": _Author(author_id, bot),
                "type": (cb.discord.MessageType.default
                         if resolved_type is None else resolved_type),
            })()
        else:
            self.resolved = None
        self.message_id = message_id


class _Message:
    _next_id = 1

    def __init__(self, uid, *, type=None, bot=False, mentions=(),
                 reference=None, mid=None):
        self.__class__._next_id += 1
        self.id = (mid if mid is not None
                   else self.__class__._next_id)
        self.author = _Author(uid, bot)
        self.type = (cb.discord.MessageType.default
                     if type is None else type)
        self.mentions = [m if isinstance(m, _Author) else _Author(m)
                         for m in mentions]
        self.reference = reference


class _Response:
    status = 500
    reason = "boom"

    def __str__(self):
        return "500 boom"


class _Channel:
    def __init__(self, name, messages=(), *, readable=True, broken=False,
                 manage_threads=True, archived=(), private_archived=()):
        self.name, self.id = name, name
        self._messages = list(messages)
        self._readable = readable
        self._broken = broken
        self._manage_threads = manage_threads
        self._archived = list(archived)
        self._private_archived = list(private_archived)
        self.history_kwargs = None

    def permissions_for(self, me):
        return _Perms(self._readable, self._manage_threads)

    async def history(self, **kwargs):
        self.history_kwargs = kwargs
        if self._broken:
            raise cb.discord.HTTPException(_Response(), "boom")
        for message in self._messages:
            yield message

    async def archived_threads(self, **kwargs):
        source = (self._private_archived if kwargs.get("private")
                  else self._archived)
        for thread in source:
            yield thread


class _Member:
    def __init__(self, uid, role_ids=(), *, admin=False, bot=False,
                 joined_days_ago=30, top_position=None, fail_kick=False,
                 fail_forbidden=False):
        self.id, self.bot = uid, bot
        self.display_name = f"u{uid}"
        self.roles = [_Role(r) for r in role_ids]
        if top_position is None:
            self.top_role = max(
                self.roles, key=lambda r: r.position, default=_Role(0, 0))
        else:
            self.top_role = _Role(0, top_position)
        self.guild_permissions = _MemberPerms(administrator=admin)
        self.joined_at = NOW - timedelta(days=joined_days_ago)
        self._fail_kick = fail_kick
        self._fail_forbidden = fail_forbidden
        self.kicks = []

    async def kick(self, reason=""):
        if self._fail_forbidden:
            raise cb.discord.Forbidden(_Response(), "forbidden")
        if self._fail_kick:
            raise cb.discord.HTTPException(_Response(), "kick failed")
        self.kicks.append(reason)


class _Guild:
    def __init__(self, members, channels, *, voice_channels=(),
                 stage_channels=(), threads=(), forums=(),
                 chunk_fails=False, active_threads_extra=(),
                 active_threads_fails=False, audit_entries=(),
                 log_channel=None, view_audit_log=True, kick_members=True,
                 missing_roles=()):
        self.id, self.owner_id = 42, 999
        self.members = members
        self.member_count = len(members)
        self.text_channels = channels
        self.voice_channels = list(voice_channels)
        self.stage_channels = list(stage_channels)
        self.threads = list(threads)
        self.forums = list(forums)
        self._chunk_fails = chunk_fails
        self._active_threads_extra = list(active_threads_extra)
        self._active_threads_fails = active_threads_fails
        self._audit_entries = list(audit_entries)
        self._missing_roles = set(missing_roles)
        self._log_channel = log_channel
        self.audit_kwargs = None
        self.me = _Member(1, bot=True)
        self.me.top_role = _Role(77, pos=100)
        self.me.guild_permissions = _MemberPerms(
            view_audit_log=view_audit_log, kick_members=kick_members)

    async def chunk(self):
        if self._chunk_fails == "timeout":
            raise asyncio.TimeoutError()
        if self._chunk_fails:
            raise cb.discord.HTTPException(_Response(), "chunk boom")
        return list(self.members)

    async def active_threads(self):
        if self._active_threads_fails:
            raise cb.discord.HTTPException(_Response(), "threads boom")
        return list(self._active_threads_extra)

    async def audit_logs(self, **kwargs):
        self.audit_kwargs = kwargs
        for entry in self._audit_entries:
            yield entry

    def get_role(self, rid):
        return None if rid in self._missing_roles else _Role(rid)

    def get_channel(self, cid):
        return self._log_channel


class _AuditEntry:
    def __init__(self, uid, *, added=(), removed=()):
        self.target = type("T", (), {"id": uid})()
        self.changes = type("C", (), {
            "after": type("A", (), {
                "roles": [_Role(r) for r in added]})(),
            "before": type("B", (), {
                "roles": [_Role(r) for r in removed]})(),
        })()


class _LogChannel:
    def __init__(self, fail=False):
        self.calls = []
        self._fail = fail

    async def send(self, content, **kwargs):
        if self._fail:
            raise RuntimeError("report boom")
        self.calls.append((content, kwargs))


class _Category:
    """ForumChannel/CategoryChannel：可 get_channel 到，但不能 send。"""


def _cfg(tmp_path, *, dry_run=False, purge_day=1, allow_partial=False,
         log_channel_id=None, no_roles=False, min_messages=30,
         min_interactions=3, window_months=2):
    return cb.Config(
        token="x", guild_id=42,
        clean_role_ids=set() if no_roles else {10},
        exempt_role_ids=set() if no_roles else {55},
        min_messages=min_messages, min_interactions=min_interactions,
        window_months=window_months,
        join_protect_days=7, purge_day=purge_day,
        check_hours=6, dry_run=dry_run,
        db_path=str(tmp_path / "state.db"), log_channel_id=log_channel_id,
        allow_partial_coverage=allow_partial)


PARTNER_A, PARTNER_B, PARTNER_C = 100, 101, 102


def _member_messages():
    msgs = []
    # 10: 29 条，互动 2 人 -> 踢
    msgs += [_Message(
        10, mentions=((PARTNER_A,) if i == 0 else
                      (PARTNER_B,) if i == 1 else ()))
        for i in range(29)]
    # 11: 30 条，互动 0 -> 保留（消息阈值）
    msgs += [_Message(11) for _ in range(30)]
    # 12: 29 条，互动 3 人 -> 保留（互动阈值）
    msgs += [_Message(
        12, mentions=((PARTNER_A,) if i == 0 else
                      (PARTNER_B,) if i == 1 else
                      (PARTNER_C,) if i == 2 else ()))
        for i in range(29)]
    msgs += [_Message(13) for _ in range(3)]          # 新入群保护
    msgs += [_Message(14) for _ in range(5)]          # 豁免组
    msgs += [_Message(15) for _ in range(5)]          # 管理员
    msgs += [_Message(999) for _ in range(5)]         # 服主
    msgs += [_Message(16) for _ in range(5)]          # bot
    msgs += [_Message(17) for _ in range(5)]          # 非目标组
    # 18: 29 条，其中 3 条回复 -> 互动 3 人 -> 保留（回复计数）
    msgs += [
        _Message(PARTNER_A, mid=7001),
        _Message(PARTNER_B, mid=7002),
        _Message(PARTNER_C, mid=7003),
    ]
    msgs += [
        _Message(18, type=cb.discord.MessageType.reply,
                 reference=_Ref(PARTNER_A)),
        _Message(18, type=cb.discord.MessageType.reply,
                 reference=_Ref(message_id=7002, resolved=False)),
        _Message(18, type=cb.discord.MessageType.reply,
                 reference=_Ref(PARTNER_C)),
    ]
    msgs += [_Message(18) for _ in range(26)]
    # 19: 窗口结束后入群 -> 保护
    msgs += [_Message(19)]
    # 21: 29 普通 + 1 上下文菜单 = 30 -> 保留
    msgs += [_Message(21) for _ in range(29)]
    msgs += [_Message(21, type=cb.discord.MessageType.context_menu_command)]
    return msgs


def _guild(log_channel=None):
    kick = _Member(10, {10})
    count_keep = _Member(11, {10})
    interact_keep = _Member(12, {10})
    newbie = _Member(13, {10}, joined_days_ago=3)
    exempt = _Member(14, {10, 55})
    admin = _Member(15, {10}, admin=True)
    owner = _Member(999, {10})
    robot = _Member(16, {10}, bot=True)
    outsider = _Member(17, {20})
    replier = _Member(18, {10})
    # 10 天前入群（12/1 12:00 UTC），已晚于窗口结束（11/30 16:00 UTC）：
    # 旧「距当前不足 7 天」口径会误踢，窗口结束锚点必须豁免。
    after_end = _Member(19, {10}, joined_days_ago=10)
    context_user = _Member(21, {10})
    # 互动对象必须是当前仍在服务器里的非 bot 成员，否则不计入互动人数。
    partners = [_Member(PARTNER_A, {20}), _Member(PARTNER_B, {20}),
                _Member(PARTNER_C, {20})]
    members = [kick, count_keep, interact_keep, newbie, exempt, admin,
               owner, robot, outsider, replier, after_end, context_user]
    members += partners
    channel = _Channel("general", _member_messages())
    return (_Guild(members, [channel], log_channel=log_channel),
            channel, kick, replier)


async def _purge_scenario(tmp_path):
    guild, channel, kick, replier = _guild()
    cfg = _cfg(tmp_path)
    store = cb.StateStore(cfg.db_path)
    try:
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert kick.kicks, "29 条、互动 2 人应被踢"
        assert "互动 2 人" in kick.kicks[0]
        assert not replier.kicks, "29 条 + 3 个回复对象应保留"
        assert not next(m for m in guild.members if m.id == 11).kicks
        assert not next(m for m in guild.members if m.id == 12).kicks
        # 窗口结束后入群的人必须豁免（不能按运行时间算 10 天 < 7 天）
        assert not next(m for m in guild.members if m.id == 19).kicks
        # 29 条普通 + 1 条上下文菜单命令 = 30 条，命令调用也算有效消息
        assert not next(m for m in guild.members if m.id == 21).kicks
        assert all(not m.kicks for m in guild.members if m is not kick)
        assert store.get("purged_window") == "2026-11"
        assert store.get("previewed_window") is None
        start, end, _ = cb.window_range(date(2026, 11, 1), 2)
        assert channel.history_kwargs["after"] == start
        assert channel.history_kwargs["before"] == end
        assert channel.history_kwargs["oldest_first"] is True
        # 同一目标窗口不会重复结算
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert len(kick.kicks) == 1
    finally:
        store.close()


def test_purge_monthly_semantics(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_purge_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _ghost_partner_scenario(tmp_path):
    kick = _Member(10, {10})
    channel = _Channel("general", [
        _Message(10, mentions=(201, 202, 203)),
    ])
    guild = _Guild([kick], [channel])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        # 提及的用户不在服务器里：消息数 1、互动 0，仍应清理
        assert kick.kicks
    finally:
        store.close()


def test_non_member_mentions_do_not_count(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_ghost_partner_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _departed_partner_scenario(tmp_path):
    victim = _Member(10, {10})
    channel = _Channel("general", [
        _Message(10, mentions=(100, 101, 102)),
        # 这三个窗口内发过消息、但结算前已退群的人，仍算真实互动对象
        _Message(100), _Message(101), _Message(102),
    ])
    guild = _Guild([victim], [channel])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not victim.kicks
    finally:
        store.close()


def test_departed_partner_with_in_window_message_counts(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_departed_partner_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _partial_member_cache_scenario(tmp_path):
    kick = _Member(10, {10})
    channel = _Channel("general", [_Message(10)])
    guild = _Guild([kick], [channel])
    guild.member_count = 2  # chunk 只返回 1 个成员：残缺缓存
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
        assert channel.history_kwargs is None
    finally:
        store.close()


def test_partial_member_cache_aborts(tmp_path):
    asyncio.run(_partial_member_cache_scenario(tmp_path))


async def _missing_member_count_scenario(tmp_path):
    kick = _Member(10, {10})
    channel = _Channel("general", [_Message(10)])
    guild = _Guild([kick], [channel])
    guild.member_count = None
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
        assert channel.history_kwargs is None
    finally:
        store.close()


def test_missing_member_count_aborts(tmp_path):
    asyncio.run(_missing_member_count_scenario(tmp_path))


async def _empty_chunk_scenario(tmp_path):
    channel = _Channel("general", [_Message(10)])
    guild = _Guild([], [channel])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert store.get("purged_window") is None
        assert channel.history_kwargs is None
    finally:
        store.close()


def test_empty_chunk_aborts(tmp_path):
    asyncio.run(_empty_chunk_scenario(tmp_path))


async def _wide_window_scenario(tmp_path):
    kick = _Member(10, {10})
    log_channel = _LogChannel()
    channel = _Channel("general", [_Message(10)])
    guild = _Guild([kick], [channel], log_channel=log_channel)
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(
            guild, _cfg(tmp_path, window_months=3,
                        log_channel_id=123), store, today=TODAY)
        assert kick.kicks
        start, end, _ = cb.window_range(date(2026, 11, 1), 3)
        assert channel.history_kwargs["after"] == start
        assert channel.history_kwargs["before"] == end
        assert store.get("purged_window") == "2026-11"
        assert log_channel.calls
        assert "2026-09 ~ 2026-11" in log_channel.calls[0][0]
    finally:
        store.close()


def test_three_month_window_through_purge(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_wide_window_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _legacy_marker_scenario(tmp_path):
    kick = _Member(10, {10})
    channel = _Channel("general", [_Message(10)])
    guild = _Guild([kick], [channel])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        # 旧版单月标记不再参与判定：升级后 dry-run 和真实结算都直接
        # 结算最近窗口，而不是空等到下个月。
        store.set("purged_month", "2026-11")
        store.set("previewed_month", "2026-11")
        await cb.purge_once(
            guild, _cfg(tmp_path, dry_run=True), store, today=TODAY)
        assert not kick.kicks
        assert store.get("previewed_window") == "2026-11"
        assert store.get("purged_window") is None
        await cb.purge_once(
            guild, _cfg(tmp_path, dry_run=False), store, today=TODAY)
        assert kick.kicks
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_legacy_single_month_markers_ignored(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_legacy_marker_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _dry_run_scenario(tmp_path):
    guild, _, kick, _ = _guild()
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path, dry_run=True), store,
                            today=TODAY)
        assert not kick.kicks
        assert store.get("previewed_window") == "2026-11"
        assert store.get("purged_window") is None
        # 看完 dry-run 改 0：同一个目标月会真正执行
        await cb.purge_once(guild, _cfg(tmp_path, dry_run=False), store,
                            today=TODAY)
        assert kick.kicks
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_dry_run_then_real(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_dry_run_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _abort_scenario(tmp_path):
    kick = _Member(10, {10})
    broken = _Channel("broken", [_Message(10)], broken=True)
    guild = _Guild([kick], [broken])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_failed_channel_aborts_without_marker(tmp_path):
    asyncio.run(_abort_scenario(tmp_path))


async def _mixed_failed_scenario(tmp_path):
    kick = _Member(10, {10})
    healthy = _Channel("general", [_Message(20)])
    broken = _Channel("broken", broken=True)
    guild = _Guild([kick], [healthy, broken])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_any_failed_channel_aborts(tmp_path):
    asyncio.run(_mixed_failed_scenario(tmp_path))


async def _broken_allow_scenario(tmp_path):
    kick = _Member(10, {10})
    broken = _Channel("broken", [_Message(10)], broken=True)
    guild = _Guild([kick], [broken])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        # 读报错是瞬态错误，即使开了部分覆盖也必须中止重试
        await cb.purge_once(
            guild, _cfg(tmp_path, allow_partial=True), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_read_error_aborts_even_with_partial_coverage(tmp_path):
    asyncio.run(_broken_allow_scenario(tmp_path))


async def _empty_month_scenario(tmp_path):
    kick = _Member(10, {10})
    guild = _Guild([kick], [_Channel("empty", [])])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        # 0 条人类消息按无操作结算：推进标记，避免永久卡死
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_empty_month_settles_without_kicks(tmp_path):
    asyncio.run(_empty_month_scenario(tmp_path))


async def _partial_coverage_scenario(tmp_path, *, allow):
    kick = _Member(10, {10})
    safe = _Member(20, {10})
    readable = _Channel("general", [_Message(20) for _ in range(30)])
    hidden = _Channel("private", [_Message(10)], readable=False)
    guild = _Guild([kick, safe], [readable, hidden])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(
            guild, _cfg(tmp_path, allow_partial=allow), store, today=TODAY)
        if allow:
            assert kick.kicks and not safe.kicks
            assert store.get("purged_window") == "2026-11"
        else:
            assert not kick.kicks and not safe.kicks
            assert store.get("purged_window") is None
    finally:
        store.close()


def test_skipped_channel_fails_closed(tmp_path):
    asyncio.run(_partial_coverage_scenario(tmp_path, allow=False))


def test_partial_coverage_can_be_opt_in(tmp_path):
    asyncio.run(_partial_coverage_scenario(tmp_path, allow=True))


async def _chunk_failure_scenario(tmp_path):
    kick = _Member(10, {10})
    guild = _Guild([kick], [_Channel("general", [_Message(10)])],
                   chunk_fails=True)
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_chunk_failure_aborts(tmp_path):
    asyncio.run(_chunk_failure_scenario(tmp_path))


async def _kick_failure_scenario(tmp_path):
    bad = _Member(10, {10}, fail_kick=True)
    guild = _Guild(
        [bad], [_Channel("general", [_Message(10) for _ in range(9)])])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not bad.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_kick_failure_keeps_marker_unset(tmp_path):
    asyncio.run(_kick_failure_scenario(tmp_path))


async def _hierarchy_scenario(tmp_path):
    strong = _Member(10, {10}, top_position=100)
    guild = _Guild(
        [strong], [_Channel("general", [_Message(10) for _ in range(9)])])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not strong.kicks
        # 层级是永久跳过，不能因此永远卡住结算
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_hierarchy_skip_does_not_block_settlement(tmp_path):
    asyncio.run(_hierarchy_scenario(tmp_path))


async def _not_due_scenario(tmp_path):
    kick = _Member(10, {10})
    channel = _Channel("general", [_Message(10)])
    guild = _Guild([kick], [channel])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path, purge_day=5), store,
                            today=date(2026, 12, 3))
        assert not kick.kicks
        assert channel.history_kwargs is None
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_before_purge_day_does_nothing(tmp_path):
    asyncio.run(_not_due_scenario(tmp_path))


async def _coverage_scenario():
    text = _Channel("text", [_Message(1)])
    voice = _Channel("voice", [_Message(2)])
    stage = _Channel("stage", [_Message(3)])
    thread = _Channel("thread", [_Message(4)])
    active_private = _Channel("active-private", [_Message(8)])
    archived = _Channel("archived", [_Message(5)])
    private = _Channel("private-archived", [_Message(7)])
    text_with_archive = _Channel("text2", [], archived=[archived, thread],
                                 private_archived=[private])
    forum = _Channel("forum", [], archived=[
        _Channel("forum-post", [_Message(6)])])
    guild = _Guild([], [text, text_with_archive],
                   voice_channels=[voice], stage_channels=[stage],
                   threads=[thread], forums=[forum],
                   active_threads_extra=[active_private, thread])
    start, end, _ = cb.window_range(date(2026, 11, 1), 2)
    counts, interactions, stats = await cb.scan_window(guild, start, end)
    assert counts == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1}
    assert interactions == {}
    assert stats.messages == 8
    assert stats.pairs == 0
    assert stats.channels == 9
    assert not stats.skipped and not stats.failed


def test_thread_voice_and_archived_coverage():
    asyncio.run(_coverage_scenario())


async def _interaction_scenario():
    channel = _Channel("general", [
        _Message(1, mid=8001),
        _Message(2, mentions=(1,)),
        _Message(3, type=cb.discord.MessageType.reply, reference=_Ref(1)),
        _Message(4, type=cb.discord.MessageType.reply,
                 reference=_Ref(message_id=8001, resolved=False)),
        _Message(5, mentions=(6,)),
        _Message(6, mentions=(1,)),
        _Message(7, bot=True, mentions=(1,)),
        _Message(8, type=cb.discord.MessageType.reply, reference=_Ref(7, bot=True)),
        _Message(9, mentions=(9,)),
    ])
    guild = _Guild([], [channel])
    start, end, _ = cb.window_range(date(2026, 11, 1), 2)
    counts, interactions, stats = await cb.scan_window(guild, start, end)
    assert counts == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 8: 1, 9: 1}
    assert interactions[1] == {2, 3, 4, 6}
    assert interactions[2] == {1}
    assert interactions[3] == {1}
    assert interactions[4] == {1}
    assert interactions[5] == {6}
    assert interactions[6] == {5, 1}
    assert 7 not in interactions      # bot 发言不建边
    assert 8 not in interactions      # 回复 bot 不算互动
    assert 9 not in interactions      # 自引用不建边
    assert stats.messages == 8
    assert stats.pairs == 5


def test_interactions_from_reply_and_mention():
    asyncio.run(_interaction_scenario())


async def _edge_filter_scenario():
    channel = _Channel("general", [
        _Message(1, mid=9001),
        # 转发不是回复，不建边
        _Message(2, type=cb.discord.MessageType.reply,
                 reference=_Ref(
                     author_id=1,
                     ref_type=cb.discord.MessageReferenceType.forward)),
        # 提及 bot 不建边
        _Message(3, mentions=(_Author(99, bot=True),)),
        _Message(99, bot=True, mid=9002),
        # 延迟解析到 bot 发言：不建边
        _Message(4, type=cb.discord.MessageType.reply,
                 reference=_Ref(message_id=9002, resolved=False)),
        # 同一对象重复提及只算一对
        _Message(5, mentions=(_Author(1), _Author(1))),
        _Message(7, type=cb.discord.MessageType.new_member, mid=9003),
        # 回复人类发的系统消息（入群/Boost 通知）仍算互动
        _Message(6, type=cb.discord.MessageType.reply,
                 reference=_Ref(
                     author_id=7,
                     resolved_type=cb.discord.MessageType.new_member)),
        # 延迟解析到人类发的系统消息也建边
        _Message(8, type=cb.discord.MessageType.reply,
                 reference=_Ref(message_id=9003, resolved=False)),
    ])
    guild = _Guild([], [channel])
    start, end, _ = cb.window_range(date(2026, 11, 1), 2)
    counts, interactions, stats = await cb.scan_window(guild, start, end)
    assert counts == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 8: 1}
    assert interactions == {
        1: {5}, 5: {1}, 6: {7}, 7: {6, 8}, 8: {7}}
    assert stats.messages == 7
    assert stats.pairs == 3


def test_interaction_edge_filters():
    asyncio.run(_edge_filter_scenario())


async def _counted_types_scenario():
    channel = _Channel("general", [
        *[_Message(1) for _ in range(29)],
        _Message(1, type=cb.discord.MessageType.new_member),
        *[_Message(2) for _ in range(29)],
        _Message(2, type=cb.discord.MessageType.chat_input_command),
        *[_Message(3) for _ in range(29)],
        _Message(3, type=cb.discord.MessageType.context_menu_command),
    ])
    guild = _Guild([], [channel])
    start, end, _ = cb.window_range(date(2026, 11, 1), 2)
    counts, _, stats = await cb.scan_window(guild, start, end)
    assert counts == {1: 29, 2: 30, 3: 30}
    assert stats.messages == 89


def test_counted_message_types():
    asyncio.run(_counted_types_scenario())


async def _private_blind_scenario():
    channel = _Channel("general", [_Message(1)], manage_threads=False)
    guild = _Guild([], [channel])
    start, end, _ = cb.window_range(date(2026, 11, 1), 2)
    counts, interactions, stats = await cb.scan_window(guild, start, end)
    assert counts == {1: 1}
    assert interactions == {}
    assert any("私密归档线程" in name for name in stats.skipped)


def test_private_threads_without_manage_is_blind():
    asyncio.run(_private_blind_scenario())


async def _private_blind_purge_scenario(tmp_path):
    kick = _Member(10, {10})
    channel = _Channel("general", [_Message(10) for _ in range(9)],
                       manage_threads=False)
    guild = _Guild([kick], [channel])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_private_thread_blind_fails_closed(tmp_path):
    asyncio.run(_private_blind_purge_scenario(tmp_path))


async def _skipped_channel_scenario():
    kick = _Member(10, {10})
    readable = _Channel("general", [_Message(10) for _ in range(9)])
    hidden = _Channel("private", [_Message(10) for _ in range(5)],
                      readable=False)
    guild = _Guild([kick], [readable, hidden])
    start, end, _ = cb.window_range(date(2026, 11, 1), 2)
    counts, interactions, stats = await cb.scan_window(guild, start, end)
    assert counts == {10: 9}
    assert interactions == {}
    assert stats.channels == 1
    assert stats.messages == 9
    assert any("private" in name for name in stats.skipped)


def test_unreadable_channel_is_skipped():
    asyncio.run(_skipped_channel_scenario())


async def _backlog_scenario(tmp_path):
    member = _Member(10, {10}, joined_days_ago=120)
    guild = _Guild(
        [member],
        [_Channel("general", [_Message(10) for _ in range(9)])])
    store = cb.StateStore(str(tmp_path / "state.db"))
    cfg = _cfg(tmp_path)
    try:
        store.set("purged_window", "2026-09")
        # 十二月跑：先把漏掉的十月补上（只报告），再真实结算十一月
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert not member.kicks, "补算月份只报告，不踢人"
        assert store.get("purged_window") == "2026-10"
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert member.kicks, "最近完整月 11 月应真实清理"
        assert store.get("purged_window") == "2026-11"
        # 已经追上最近完整月，不再往前追溯
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_backlog_catches_up_missing_months(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_backlog_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _chunk_timeout_scenario(tmp_path):
    kick = _Member(10, {10})
    guild = _Guild([kick], [_Channel("general", [_Message(10)])],
                   chunk_fails="timeout")
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_chunk_timeout_aborts(tmp_path):
    asyncio.run(_chunk_timeout_scenario(tmp_path))


async def _forbidden_kick_scenario(tmp_path):
    bad = _Member(10, {10}, fail_forbidden=True)
    guild = _Guild(
        [bad], [_Channel("general", [_Message(10) for _ in range(9)])])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not bad.kicks
        # 权限/层级拒绝是永久跳过，不应阻塞标记
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_forbidden_kick_is_permanent_skip(tmp_path):
    asyncio.run(_forbidden_kick_scenario(tmp_path))


async def _audit_grant_scenario(tmp_path):
    member = _Member(10, {10}, joined_days_ago=60)
    guild = _Guild(
        [member],
        [_Channel("general", [_Message(10) for _ in range(9)])],
        audit_entries=[_AuditEntry(10, added={10})])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not member.kicks
        assert guild.audit_kwargs["after"] == cb.month_range(
            date(2026, 11, 1))[1]
        assert guild.audit_kwargs["action"] is (
            cb.discord.AuditLogAction.member_role_update)
        assert guild.audit_kwargs["oldest_first"] is True
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_role_granted_after_month_end_is_exempt(tmp_path):
    asyncio.run(_audit_grant_scenario(tmp_path))


async def _audit_exempt_loss_scenario(tmp_path):
    member = _Member(13, {10}, joined_days_ago=60)  # 55 月底后被移除
    guild = _Guild(
        [member],
        [_Channel("general", [_Message(13) for _ in range(5)])],
        audit_entries=[_AuditEntry(13, removed={55})])
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not member.kicks
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_exempt_role_removed_after_month_end_is_exempt(tmp_path):
    asyncio.run(_audit_exempt_loss_scenario(tmp_path))


async def _audit_blind_scenario(tmp_path, *, allow):
    member = _Member(10, {10}, joined_days_ago=60)
    guild = _Guild(
        [member],
        [_Channel("general", [_Message(10) for _ in range(9)])],
        view_audit_log=False)
    store = cb.StateStore(str(tmp_path / "state.db"))
    cfg = _cfg(tmp_path, allow_partial=allow)
    try:
        await cb.purge_once(guild, cfg, store, today=TODAY)
        if allow:
            assert member.kicks
            assert store.get("purged_window") == "2026-11"
        else:
            assert not member.kicks
            assert store.get("purged_window") is None
    finally:
        store.close()


def test_missing_audit_log_fails_closed(tmp_path):
    asyncio.run(_audit_blind_scenario(tmp_path, allow=False))


def test_missing_audit_log_can_be_opted_out(tmp_path):
    asyncio.run(_audit_blind_scenario(tmp_path, allow=True))


async def _no_roles_scenario(tmp_path):
    member = _Member(10, {10}, joined_days_ago=60)
    guild = _Guild(
        [member],
        [_Channel("general", [_Message(10) for _ in range(9)])],
        view_audit_log=False)
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        # 未配置清理组/豁免组时，角色变动不影响资格，不需要审计日志
        await cb.purge_once(
            guild, _cfg(tmp_path, no_roles=True), store, today=TODAY)
        assert member.kicks
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_no_role_sets_skips_audit_requirement(tmp_path):
    asyncio.run(_no_roles_scenario(tmp_path))


async def _report_scenario(tmp_path):
    log = _LogChannel()
    guild, _, kick, _ = _guild(log_channel=log)
    cfg = _cfg(tmp_path, log_channel_id=123)
    store = cb.StateStore(cfg.db_path)
    try:
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert kick.kicks
        assert log.calls
        content, kwargs = log.calls[0]
        assert "已踢出" in content
        assert "`u10`" in content
        assert "互动 2 人" in content
        mentions = kwargs["allowed_mentions"]
        assert mentions.everyone is False
        assert mentions.users is False
    finally:
        store.close()


def test_report_escapes_names_and_disables_mentions(tmp_path):
    asyncio.run(_report_scenario(tmp_path))


async def _report_category_scenario(tmp_path):
    guild, _, kick, _ = _guild(log_channel=_Category())
    cfg = _cfg(tmp_path, log_channel_id=123)
    store = cb.StateStore(cfg.db_path)
    try:
        # 日志频道是分类/论坛（不可 send）：只告警，不能阻塞结算
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert kick.kicks
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_report_to_non_messageable_channel_does_not_block(tmp_path):
    asyncio.run(_report_category_scenario(tmp_path))


async def _long_report_scenario(tmp_path):
    log = _LogChannel()
    members = [_Member(100 + i, {10}, joined_days_ago=60) for i in range(35)]
    for member in members:
        member.display_name = "x" * 80 + f"-{member.id}"
    guild = _Guild(
        members,
        [_Channel("general", [_Message(200) for _ in range(10)])],
        log_channel=log)
    cfg = _cfg(tmp_path, log_channel_id=123)
    store = cb.StateStore(cfg.db_path)
    try:
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert len(log.calls) >= 2
        assert all(cb._msg_len(content) <= 1900
                   for content, _ in log.calls)
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_long_report_is_split(tmp_path):
    interval = cb.ACTION_INTERVAL
    cb.ACTION_INTERVAL = 0
    try:
        asyncio.run(_long_report_scenario(tmp_path))
    finally:
        cb.ACTION_INTERVAL = interval


async def _active_threads_failure_scenario(tmp_path):
    kick = _Member(10, {10})
    guild = _Guild([kick], [_Channel("general", [_Message(10)])],
                   active_threads_fails=True)
    store = cb.StateStore(str(tmp_path / "state.db"))
    try:
        await cb.purge_once(guild, _cfg(tmp_path), store, today=TODAY)
        assert not kick.kicks
        assert store.get("purged_window") is None
    finally:
        store.close()


def test_active_threads_failure_aborts(tmp_path):
    asyncio.run(_active_threads_failure_scenario(tmp_path))


async def _missing_role_scenario(tmp_path, *, allow):
    member = _Member(10, {10}, joined_days_ago=60)
    guild = _Guild(
        [member],
        [_Channel("general", [_Message(10) for _ in range(9)])],
        missing_roles={55})
    store = cb.StateStore(str(tmp_path / "state.db"))
    cfg = _cfg(tmp_path, allow_partial=allow)
    try:
        await cb.purge_once(guild, cfg, store, today=TODAY)
        if allow:
            assert member.kicks
            assert store.get("purged_window") == "2026-11"
        else:
            assert not member.kicks
            assert store.get("purged_window") is None
    finally:
        store.close()


def test_missing_configured_role_fails_closed(tmp_path):
    asyncio.run(_missing_role_scenario(tmp_path, allow=False))


def test_missing_configured_role_can_be_opted_out(tmp_path):
    asyncio.run(_missing_role_scenario(tmp_path, allow=True))


async def _report_exception_scenario(tmp_path):
    log = _LogChannel(fail=True)
    guild, _, kick, _ = _guild(log_channel=log)
    cfg = _cfg(tmp_path, log_channel_id=123)
    store = cb.StateStore(cfg.db_path)
    try:
        await cb.purge_once(guild, cfg, store, today=TODAY)
        assert kick.kicks
        # 报告发送抛非 HTTP 异常也不能挡住结算标记
        assert store.get("purged_window") == "2026-11"
    finally:
        store.close()


def test_report_exception_does_not_block_marker(tmp_path):
    asyncio.run(_report_exception_scenario(tmp_path))
