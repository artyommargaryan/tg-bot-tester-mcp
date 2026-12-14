# Unofficial Telegram Bot Tester (tg-bot-tester-mcp): implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An open-source, PyPI-installable stdio MCP server (`uvx tg-bot-tester-mcp`) that logs in as a Telegram user through Telethon so Claude Code can message an allow-listed bot, press its buttons, and check its replies.

**Architecture:** `server.py` registers eight tools on an `MCPServer` and delegates each to a plain async function in `tools.py`. Those functions use one `TelegramSession` (`client.py`), which owns the single lazily created Telethon client, the allow-list, a lock per bot, send spacing, and event listening. Waiting (`waiting.py`), serialization (`serialize.py`), button lookup (`buttons.py`) and input checks (`guards.py`) are pure and unit-tested without Telegram; tool logic is tested against a scripted `FakeClient`.

**Tech Stack:** Python ≥3.11 (local: 3.14), `mcp>=2.3,<3` (`MCPServer`), `telethon>=1.40,<2`, `python-dotenv`, `pytest`, `pytest-asyncio`, `uv`, hatchling, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-14-tg-bot-tester-mcp-design.md`

## Global Constraints

- Names: distribution, console script, MCP server name and repo `tg-bot-tester-mcp`; Python package `tg_bot_tester_mcp`; human-readable title "Unofficial Telegram Bot Tester" (titles only). Never "Telegram" in a title without "Unofficial" before it. MCP Registry name `io.github.artyommargaryan/tg-bot-tester-mcp`.
- Safety defaults are not configurable: `TG_ALLOWED_BOTS` is required and holds valid usernames only, the 0.5 s spacing is a constant, and `flood_sleep_threshold=0`.
- No API ID, API hash, phone number or session file in the repo or its history.
- Import the server class as `from mcp.server.mcpserver import MCPServer`; `mcp.server.fastmcp` raises in mcp 2.x.
- Nothing may write to stdout in the server process: no `print`, logging to stderr only.
- Every tool returns a JSON object. A failure is `{"error": {"code": str, "message": str, ...}}`, never a stack trace.
- Error codes: `not_logged_in`, `bot_not_allowed`, `bot_not_found`, `button_not_found`, `button_not_supported`, `message_not_found`, `flood_wait`, `file_not_allowed`, `file_not_found`, `invalid_argument`, `config_error`, `network_error`, `telegram_error`, `internal_error`.
- `timeout`: default `TG_DEFAULT_TIMEOUT` (10 s), capped at 60 s. Quiet period after the expected replies: 1.5 s. Outgoing sends at least 0.5 s apart (account-wide).
- Message text over 4,000 characters is cut to 4,000 and gets `"truncated": true`.
- Telethon client built with `flood_sleep_threshold=0`.
- Never log or return the session string, API hash or phone number.
- `row`/`col` for buttons are 0-based, matching the `buttons[][]` arrays in results.
- Text the tester sends goes out as plain text (`parse_mode=None`).
- Every commit message ends with the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. `send_file` pointed at `.env` or a `*.session` file: under `uvx` the working directory is the bot's repo, whose `.env` holds the bot's own secrets. Must be refused with `file_not_allowed` (test in Task 1).
2. A path that escapes an allowed folder through `..` or a symlink must be refused (test in Task 1).
3. One bot written different ways (`@Demo_Bot`, `demo_bot`, ` @demo_bot `) must count as the same allowed bot and share one lock (tests in Tasks 1 and 4).
4. A username in `TG_ALLOWED_BOTS` that resolves to a person or a channel must be refused with `bot_not_allowed`, since no tool may message people (test in Task 4).
5. A bot that sends "Loading…" and then edits it to the answer must come back as one reply with the final text, not two (test in Task 3).

---

### Task 1: Project scaffold, config, errors and input guards

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `src/tg_bot_tester_mcp/__init__.py`, `src/tg_bot_tester_mcp/config.py`, `src/tg_bot_tester_mcp/errors.py`, `src/tg_bot_tester_mcp/guards.py`
- Test: `tests/test_config.py`, `tests/test_guards.py`

**Interfaces:**
- Produces:
  - `errors.ToolFailure(code: str, message: str, **extra)` (an `Exception`) with `.code`, `.message`, `.extra` and `.to_dict() -> dict` giving `{"error": {"code", "message", **extra}}`.
  - `config.Config` frozen dataclass: `api_id: int`, `api_hash: str`, `session_path: Path` (absolute, always ends in `.session`), `allowed_bots: frozenset[str]` (normalized), `default_timeout: float`, `test_dc: bool`, `upload_dirs: tuple[Path, ...]` (resolved).
  - `config.load_config(env: Mapping[str, str] | None = None, *, require_bots: bool = True, cwd: Path | None = None) -> Config`. With `env=None` it merges the `TG_*` keys of `dotenv_values(cwd / ".env")` under `os.environ` (environment wins; `os.environ` is never modified; never `find_dotenv`, which searches from the package's folder). Default session path: `$XDG_CONFIG_HOME/tg-bot-tester-mcp/tester.session`, falling back to `~/.config/...`. Each allowed bot must match `^[a-z0-9_]{5,32}$` after normalizing. Raises `ToolFailure("config_error", ...)`, naming the variable but never echoing a secret value.
  - `config.default_session_path(env: Mapping[str, str]) -> Path`.
  - `guards.MAX_TIMEOUT = 60.0`; `guards.normalize_username(name: str) -> str` (strip spaces and a leading `@`, lowercase); `guards.check_allowed(bot: str, cfg: Config) -> str` (normalized name, or `ToolFailure("bot_not_allowed")` whose message lists the allowed bots as `@name`); `guards.clamp_timeout(timeout: float | None, default: float) -> float`; `guards.check_range(name: str, value: int, low: int, high: int) -> int` (`invalid_argument` outside); `guards.resolve_upload_path(path: str, cfg: Config, cwd: Path) -> Path`.

- [ ] **Step 1: Scaffold.** `pyproject.toml`: name `tg-bot-tester-mcp`, version `0.1.0`, description `"Unofficial Telegram Bot Tester: an MCP server that lets AI agents test Telegram bots end to end as a real user"`, `readme = "README.md"`, `license = "MIT"`, `license-files = ["LICENSE"]`, `authors = [{ name = "Artyom Margaryan" }]` (no email), keywords, classifiers (Python 3.11–3.14, MIT, Testing), `[project.urls]` Homepage/Repository/Issues/Changelog on `https://github.com/artyommargaryan/tg-bot-tester-mcp`, `requires-python = ">=3.11"`, dependencies `mcp>=2.3,<3`, `telethon>=1.40,<2`, `python-dotenv>=1.0`; `[dependency-groups] dev = ["pytest>=8", "pytest-asyncio>=0.24", "jsonschema>=4"]`; `[project.scripts] tg-bot-tester-mcp = "tg_bot_tester_mcp.cli:main"`; build backend `hatchling>=1.27`, wheel `packages = ["src/tg_bot_tester_mcp"]`, sdist `include = ["src", "tests", "README.md", "LICENSE", "CHANGELOG.md"]`; `[tool.pytest.ini_options] asyncio_mode = "auto"`, `testpaths = ["tests"]`. `src/tg_bot_tester_mcp/__init__.py` sets `__version__` from `importlib.metadata.version("tg-bot-tester-mcp")`. `.gitignore`: `.env`, `*.session`, `*.session-journal`, `.venv/`, `__pycache__/`, `.pytest_cache/`. `.env.example` lists all seven `TG_*` variables from the spec's table with the defaults.

- [ ] **Step 2: Check the stack installs on this Python.** Run: `uv sync && uv run python -c "import telethon, mcp.server.mcpserver; print(telethon.__version__)"`. Expected: a 1.x version printed, no error.

- [ ] **Step 3: Write the failing tests.**

```python
# tests/test_config.py  (pass env= explicitly; never touch the real .env)
BASE = {"TG_API_ID": "123", "TG_API_HASH": "abc", "TG_ALLOWED_BOTS": "@My_Bot, other_bot"}

def test_reads_required_and_defaults(tmp_path):
    cfg = load_config(BASE, cwd=tmp_path)
    assert cfg.api_id == 123 and cfg.api_hash == "abc"
    assert cfg.allowed_bots == frozenset({"my_bot", "other_bot"})
    assert cfg.session_path == Path.home() / ".config" / "tg-bot-tester-mcp" / "tester.session"
    assert cfg.default_timeout == 10.0 and cfg.test_dc is False and cfg.upload_dirs == ()

def test_missing_hash_is_config_error_without_values(tmp_path):
    with pytest.raises(ToolFailure) as e:
        load_config({"TG_API_ID": "123", "TG_ALLOWED_BOTS": "@b"}, cwd=tmp_path)
    assert e.value.code == "config_error" and "TG_API_HASH" in e.value.message and "123" not in e.value.message

def test_non_numeric_api_id_is_config_error(tmp_path): ...       # "TG_API_ID": "abc"
def test_bots_optional_for_login(tmp_path): ...                  # require_bots=False, no TG_ALLOWED_BOTS -> ok
def test_session_suffix_added(tmp_path): ...                     # TG_SESSION_PATH="/x/me" -> Path("/x/me.session")
def test_session_default_follows_xdg(tmp_path): ...              # XDG_CONFIG_HOME=/c -> /c/tg-bot-tester-mcp/tester.session
def test_wildcard_or_bad_bot_name_is_config_error(tmp_path): ... # "*", "@a", "bad name" -> config_error
def test_dotenv_only_tg_keys_and_env_wins(tmp_path, monkeypatch):
    # tmp_path/.env holds TG_API_ID=1, TG_API_HASH=h, TG_ALLOWED_BOTS=@demo_bot, BOT_TOKEN=secret;
    # monkeypatch env TG_API_ID=2, chdir tmp_path; load_config(cwd=tmp_path)
    # -> api_id == 2, api_hash == "h", "BOT_TOKEN" not in os.environ
def test_test_dc_truthy_values(tmp_path): ...                    # "true", "1", "yes" -> True; "false" -> False
def test_upload_dirs_resolved(tmp_path): ...                     # "a, b" -> (tmp_path/"a", tmp_path/"b") resolved

# tests/test_guards.py
def test_spellings_normalize_to_one_name():                      # Review Focus 3
    assert {normalize_username(n) for n in ["@Demo_Bot", "demo_bot", " @demo_bot "]} == {"demo_bot"}

def test_unlisted_bot_refused(cfg):                              # "@someone" -> code "bot_not_allowed", message contains "@demo_bot"
def test_timeout_clamped():
    assert clamp_timeout(None, 10) == 10 and clamp_timeout(120, 10) == 60
    assert clamp_timeout(-5, 10) == 0 and clamp_timeout(None, 90) == 60
def test_range_check(): ...                                      # check_range("expect_count", 0, 1, 20) -> invalid_argument; 3 -> 3

# resolve_upload_path: cwd=tmp_path/"srv", cfg.upload_dirs=(tmp_path/"fixtures",)
def test_file_in_cwd_allowed(...): ...                           # relative "a.txt" -> absolute resolved path
def test_file_in_upload_dir_allowed(...): ...
def test_file_outside_refused(...): ...                          # file_not_allowed
def test_dotdot_escape_refused(...): ...                         # "../outside.txt" -> file_not_allowed (Review Focus 2)
def test_symlink_escape_refused(...): ...                        # link in cwd -> file outside -> file_not_allowed (Review Focus 2)
def test_secrets_refused_even_inside_cwd(...):                   # Review Focus 1
    # "tester.session", "x.session-journal", ".env", and cfg.session_path -> all file_not_allowed
def test_missing_file_and_directory(...): ...                    # nonexistent -> file_not_found; a directory -> file_not_found
```

- [ ] **Step 4: Run them to see them fail.** Run: `uv run pytest tests/test_config.py tests/test_guards.py -q`. Expected: FAIL (modules missing).

- [ ] **Step 5: Implement `config.py`, `errors.py`, `guards.py`** with the signatures above. In `resolve_upload_path`: resolve relative paths against `cwd`, then `Path.resolve(strict=False)`; refuse names `.env`, `*.session`, `*.session-journal` and `cfg.session_path` first; then require `is_relative_to` one of `cwd.resolve()` or `cfg.upload_dirs`; then require `is_file()`.

- [ ] **Step 6: Run them to see them pass.** Run: `uv run pytest tests/test_config.py tests/test_guards.py -q`. Expected: all pass.

- [ ] **Step 7: Commit.** `git add -A && git commit -m "feat: config, error type and input guards"`

---

### Task 2: Message serialization

**Files:**
- Create: `src/tg_bot_tester_mcp/serialize.py`, `tests/factories.py`
- Test: `tests/test_serialize.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `serialize.MAX_TEXT_LEN = 4000`; `serialize.serialize_message(msg: telethon.tl.custom.Message) -> dict[str, Any]` in the spec's shape; `serialize.button_type(button: TLObject) -> str`; `serialize.serialize_buttons(markup) -> list[list[dict]]`.
  - `tests/factories.py`: `BOT_ID = 777`; `make_message(id: int, text: str = "", *, out: bool = False, entities=None, reply_markup=None, media=None, edit_date=None, reply_to: int | None = None, date: datetime = DEFAULT_DATE) -> Message` building a real `telethon.tl.types.Message` with `peer_id=PeerUser(BOT_ID)`; `inline_markup(*rows)` and `keyboard_markup(*rows)` (each row a list of raw `KeyboardButton*`). `DEFAULT_DATE = datetime(2026, 12, 14, 10, 15, 2, tzinfo=UTC)`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_plain_bot_message_shape():
    assert serialize_message(make_message(1234, "Choose a plan:")) == {
        "id": 1234, "date": "2026-12-14T10:15:02Z", "from_bot": True, "text": "Choose a plan:",
        "buttons": [], "reply_keyboard": False, "media": None, "edited": False, "reply_to_id": None}

def test_outgoing_is_not_from_bot(): ...                        # out=True -> from_bot False
def test_formatting_kept_as_markdown():
    m = make_message(1, "Hello world", entities=[MessageEntityBold(0, 5)])
    assert serialize_message(m)["text"] == "**Hello** world"

def test_inline_buttons_match_spec():
    m = make_message(1, "x", reply_markup=inline_markup(
        [KeyboardButtonCallback("Free", b"free"), KeyboardButtonUrl("Docs", "https://example.com/docs")]))
    assert serialize_message(m)["buttons"] == [[{"text": "Free", "type": "callback"},
                                                {"text": "Docs", "type": "url", "url": "https://example.com/docs"}]]

@pytest.mark.parametrize("button, expected", [...])             # every TL button class -> type:
#   KeyboardButtonCallback->callback, KeyboardButtonUrl/KeyboardButtonUrlAuth->url (+url),
#   KeyboardButton->reply, KeyboardButtonSwitchInline->switch_inline (+query),
#   KeyboardButtonWebView/KeyboardButtonSimpleWebView->web_app (+url),
#   KeyboardButtonRequestPhone->request_contact, KeyboardButtonRequestGeoLocation->request_location,
#   KeyboardButtonBuy/KeyboardButtonGame->other
def test_button_types(button, expected): ...

def test_reply_keyboard_flag(): ...                             # keyboard_markup -> reply_keyboard True, type "reply"
def test_photo_media():                                         # PhotoSize size 48213
    assert media == {"type": "photo", "file_name": None, "mime_type": "image/jpeg", "size": 48213}
def test_document_media(): ...                                  # "report.pdf", "application/pdf", 1234 -> type "document"
def test_link_preview_is_not_media(): ...                       # MessageMediaWebPage -> media None
def test_long_text_truncated():
    out = serialize_message(make_message(1, "a" * 5000))
    assert len(out["text"]) == 4000 and out["truncated"] is True
def test_edited_and_reply_to(): ...                             # edit_date set -> edited True; reply_to=1200 -> 1200
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_serialize.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `serialize.py`.** Read the raw `msg.reply_markup.rows[i].buttons[j]` TL objects, not `msg.buttons` (that property needs a connected client). Text: `telethon.extensions.markdown.unparse(msg.message or "", msg.entities or [])`. Media type from Telethon's message properties, checked in this order: `photo`, `sticker`, `video_note`, `gif` → `animation`, `video`, `voice`, `audio`, `document`, `venue`, `geo` → `location`, `contact`, `poll`, `dice`, `game`, `invoice`, else `other`; `MessageMediaWebPage` → `None`. `file_name`/`mime_type`/`size` come from `msg.file` (or `None` when there is no file). Match button classes with `getattr(telethon.tl.types, name, None)` so a class missing from this Telethon layer doesn't break the import. Date: UTC, `%Y-%m-%dT%H:%M:%SZ`.

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest tests/test_serialize.py -q`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -m "feat: serialize Telethon messages to the spec's shape"`

---

### Task 3: Reply collector (waiting logic)

**Files:**
- Create: `src/tg_bot_tester_mcp/waiting.py`
- Test: `tests/test_waiting.py`

**Interfaces:**
- Consumes: `tests/factories.make_message`.
- Produces:
  - `waiting.Collected` dataclass: `replies: list[Message]`, `edited: list[Message]`, `timed_out: bool`.
  - `waiting.ReplyCollector(after_id: int = 0, *, quiet: float = 1.5)` with a settable `after_id`, plus `add_new(msg) -> None`, `add_edit(msg) -> None`, `snapshot(expect_count: int, *, count_edits: bool = False) -> Collected` and `async wait(expect_count: int, timeout: float, *, count_edits: bool = False) -> Collected`.

Rules: `add_new` ignores `msg.out` and keeps the latest copy per id. `add_edit` replaces the stored copy if that id is a new message, and otherwise stores it in edited (latest copy wins). Both record the time of the last activity and wake the waiter. `replies` holds only ids `> after_id`, sorted by id, and so does `edited`. Count = `len(replies)` plus `len(edited)` when `count_edits`. `timed_out = count < expect_count`. Wait loop (the one algorithm the tests don't pin down):

```python
deadline = now + timeout
while True:
    reached = count() >= expect_count
    wake_at = min((last_activity or start) + quiet, deadline) if reached else deadline
    if now() >= wake_at: break
    await wait_for(activity.wait(), wake_at - now()) (ignore TimeoutError); activity.clear()
```

- [ ] **Step 1: Write the failing tests** (all with `quiet=0.05`; a helper `emit_later(collector, delay, msg, edit=False)` schedules an `add_new`/`add_edit`).

```python
async def test_returns_after_first_reply_and_quiet():     # emit id 11 at 0.02s, timeout 2 -> 1 reply, not timed out, elapsed < 0.5
async def test_three_parts_with_expect_count_3():         # ids 11,12,13 at 0.02/0.10/0.18 -> 3 replies in id order
async def test_quick_parts_return_together_with_expect_1(): # 11,12,13 within 0.03s -> all 3
async def test_silent_bot_times_out():                    # timeout 0.2 -> replies [], timed_out True, 0.2 <= elapsed < 0.4
async def test_partial_then_timeout():                    # expect 3, one arrives -> 1 reply, timed_out True
async def test_ignores_outgoing_and_old():                # after_id 10: out msg id 12, bot msg id 9 -> not in replies
async def test_after_id_set_late_drops_earlier():         # add id 5, then after_id = 10 -> excluded
async def test_edit_of_reply_replaces_it():               # Review Focus 5
    # new id 11 "Loading", edit id 11 "Done" -> replies == [id 11] with message "Done"; edited == []
async def test_edit_of_older_message_goes_to_edited():    # after_id 10, edit id 7 -> edited [id 7]; count_edits=True satisfies expect 1
async def test_edit_not_counted_without_count_edits():    # same edit, count_edits False -> timed_out True
async def test_duplicate_new_message_deduped():           # id 11 twice -> one reply
async def test_messages_added_before_wait_count():        # add id 11, then wait -> returns after quiet, not timed out
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_waiting.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `waiting.py`** using `asyncio.Event` and `asyncio.get_running_loop().time()`.

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest tests/test_waiting.py -q`. Expected: all pass, suite under 3 s.

- [ ] **Step 5: Commit.** `git commit -m "feat: reply collector with expect_count, quiet period and timeout"`

---

### Task 4: Telegram session (client, allow-list, locks, spacing, listening)

**Files:**
- Create: `src/tg_bot_tester_mcp/client.py`, `tests/fakes.py`
- Test: `tests/test_client.py`

**Interfaces:**
- Consumes: `Config`, `ToolFailure`, `guards.check_allowed`, `guards.normalize_username`, `ReplyCollector`, `Collected`.
- Produces:
  - `client.make_client(cfg: Config) -> TelegramClient`: `TelegramClient(str(cfg.session_path), cfg.api_id, cfg.api_hash, flood_sleep_threshold=0, connection_retries=3, receive_updates=True)`. With `cfg.test_dc` and no stored auth key, it calls `client.session.set_dc(2, "149.154.167.40", 443)`. `login.py` uses the same function.
  - `client.Chat` dataclass: `client`, `entity: types.User`, `username: str`.
  - `client.TelegramSession(cfg: Config, *, client_factory=make_client, send_interval: float = 0.5, quiet: float = 1.5, connect_timeout: float = 15.0)` with:
    - `async get_client()`: if `cfg.session_path` doesn't exist, raises `not_logged_in` **without calling the factory** (constructing a `TelegramClient` would create the file). Otherwise it builds the client once, connects with `wait_for(connect_timeout)` (timeout or `OSError` → `network_error`), and checks `is_user_authorized()`. If that's false it disconnects, forgets the client and raises `not_logged_in`, whose message says to run `tg-bot-tester-mcp login`. It reconnects when `is_connected()` is false.
    - `async reset()`: disconnects and forgets the client (used after Telegram says the session is revoked).
    - `lock(bot: str) -> asyncio.Lock`: one per normalized name.
    - `chat(bot)`: an async context manager. It runs `check_allowed` (before any connection), takes the lock, then `get_client()`, then resolves the bot with `get_entity("@name")`, cached per name. `ValueError`, `UsernameNotOccupiedError` or `UsernameInvalidError` → `bot_not_found`; a result that isn't a `User` with `.bot` → `bot_not_allowed`, "is not a bot". It yields a `Chat`.
    - `async send_text(chat, text) -> Message`: waits for the spacing, then `client.send_message(entity, text, parse_mode=None)`.
    - `async throttle()`: sleeps until `send_interval` has passed since the last outgoing request, then records now. Every outgoing request uses it, including callback clicks and uploads.
    - `listen(chat, after_id: int = 0)`: an async context manager yielding a `ReplyCollector(after_id, quiet=self.quiet)`. It adds a handler for `events.NewMessage(chats=entity, incoming=True)` → `add_new(event.message)` and one for `events.MessageEdited(chats=entity)` → `add_edit(event.message)`, and removes both on exit.
    - `async collect(chat, collector, *, expect_count: int, timeout: float, count_edits: bool = False) -> Collected`: runs `collector.wait(...)`, then reads up to 50 messages after `collector.after_id` (`get_messages(entity, min_id=..., limit=50)`), passes each to `add_new`, and returns `collector.snapshot(...)`. That catches replies whose update event was missed.
  - `tests/fakes.py` `FakeClient`: `bot` (a `User(id=BOT_ID, username="demo_bot", bot=True)`), `history: list[Message]`, `sent: list[tuple[str, dict]]`, `requests: list`, `authorized: bool = True`, and `entities: dict[str, Any]` (what `get_entity` returns; default `{"@demo_bot": bot}`). Methods: `script(trigger_text, *replies, delay=0.01)` (when the user sends that text, the replies go into `history` and are emitted as new messages after `delay`, with ids taken from a counter); `on_request(request_type, handler)`; `emit_new(msg)`; `emit_edit(msg)`. It also implements the Telethon calls used: `connect`, `is_connected`, `is_user_authorized`, `disconnect`, `get_entity`, `get_messages(entity, limit=None, min_id=0, reverse=False, ids=None)` (returns `telethon.helpers.TotalList` with `.total`), `send_message`, `send_file`, `add_event_handler`, `remove_event_handler` and `__call__(request)`. Dispatch edits before new messages: `MessageEdited` is a subclass of `NewMessage`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_missing_session_is_not_logged_in_and_creates_nothing(tmp_path): # factory never called; file still absent
async def test_unauthorized_session_is_not_logged_in(...):    # fake.authorized False -> not_logged_in; next call calls factory again
async def test_client_built_once(...):                        # two get_client() -> factory called once
async def test_unlisted_bot_refused_before_connecting(...):   # chat("@other") -> bot_not_allowed, factory not called
async def test_allowed_name_that_is_a_person_refused(...):    # Review Focus 4: entities["@demo_bot"] = User(bot=False) -> bot_not_allowed
async def test_unknown_username_is_bot_not_found(...):        # get_entity raises ValueError -> bot_not_found
async def test_lock_shared_across_spellings(...):             # Review Focus 3: lock("@Demo_Bot") is lock("demo_bot")
async def test_sends_are_spaced(...):                         # send_interval=0.1: two send_text -> second >= 0.1s after first
async def test_sent_text_is_plain(...):                       # fake.sent[-1] kwargs parse_mode is None
async def test_listen_registers_and_removes_handlers(...):    # 2 handlers inside, 0 after
async def test_collect_sweeps_history_for_missed_reply(...):  # reply put in history but never emitted -> returned
def test_make_client_settings(tmp_path):                      # flood_sleep_threshold == 0; test_dc -> session.dc_id == 2,
                                                              # session.server_address == "149.154.167.40"
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_client.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `client.py` and `tests/fakes.py`** to the interfaces above.

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -m "feat: Telegram session with allow-list, per-bot locks, spacing and listening"`

---

### Task 5: Error mapping and the messaging tools

**Files:**
- Create: `src/tg_bot_tester_mcp/tools.py`
- Test: `tests/test_tools_messaging.py`

**Interfaces:**
- Consumes: `TelegramSession`, `Chat`, `serialize_message`, `guards.*`, `FakeClient`.
- Produces (every tool function takes `tg: TelegramSession` first and returns `dict`):
  - `async guarded(make_call: Callable[[], Awaitable[dict]], *, on_logged_out: Callable[[], Awaitable[None]] | None = None) -> dict`. It maps `ToolFailure` → `.to_dict()`; `FloodWaitError` → `flood_wait` with `seconds`; `telethon.errors.UnauthorizedError` → `not_logged_in` after awaiting `on_logged_out`; other `RPCError` → `telegram_error` (`"<ClassName>: <message>"`); `ConnectionError`, `OSError` or `TimeoutError` → `network_error`; any other exception → `internal_error` with the message `"unexpected <ClassName>; see the server log"`, logging the traceback to stderr.
  - `send_message(tg, bot, text, wait=True, timeout=None, expect_count=1)` → `{"sent_id", "replies", "timed_out"}`. With `wait=False`: `replies` is `[]` and `timed_out` is `False`.
  - `send_file(tg, bot, path, caption=None, as_photo=False, wait=True, timeout=None)` → same shape. Checks the path with `resolve_upload_path` (cwd = `Path.cwd()`) before anything is sent. Sends with `client.send_file(entity, file, caption=caption or "", force_document=not as_photo, parse_mode=None)` after `throttle()`.
  - `get_messages(tg, bot, limit=10, after_id=None)` → `{"messages"}`, oldest first, both sides of the chat; `limit` must be 1–100. Without `after_id`: the newest `limit` messages, reversed. With it: the first `limit` messages after it (`min_id=after_id, reverse=True`).
  - `wait_for_reply(tg, bot, after_id, timeout=None, expect_count=1)` → `{"replies", "timed_out"}`. It starts `listen` first, then adds what's already in the history after `after_id`, then calls `collect`.
  - `expect_count` must be 1–20 everywhere it appears.

- [ ] **Step 1: Write the failing tests** (`tg` built over a `FakeClient` with `quiet=0.05`, `send_interval=0`, and a touched session file in `tmp_path`).

```python
async def test_guarded_maps_errors():  # table: ToolFailure("bot_not_allowed") -> same code;
    # FloodWaitError(request=None, capture=37) -> {"code": "flood_wait", "seconds": 37};
    # AuthKeyUnregisteredError(request=None) -> not_logged_in and on_logged_out awaited;
    # RPCError -> telegram_error; ConnectionError -> network_error;
    # RuntimeError("secret") -> internal_error and "secret" not in message
async def test_start_returns_reply_in_one_call(): # script("/start", welcome) -> sent_id set, replies == [welcome dict], not timed out
async def test_three_part_reply_with_expect_count_3(): # 3 scripted parts -> 3 replies
async def test_silent_bot_times_out(): # timeout=0.3 -> timed_out True, elapsed < 0.3 + 2
async def test_no_wait(): # wait=False -> replies [] and timed_out False
async def test_wait_for_reply_includes_reply_already_arrived(): # send wait=False; reply lands in history; wait_for_reply(after_id=sent_id) returns it
async def test_get_messages_oldest_first_both_sides(): # history [out 1, bot 2, out 3] -> ids [1, 2, 3], from_bot [False, True, False]
async def test_get_messages_after_id(): ... # after_id=1, limit=1 -> [2]
async def test_get_messages_limit_range(): ... # limit=0 -> invalid_argument
async def test_send_file_refused_path_sends_nothing(): # "/etc/passwd" -> file_not_allowed; fake.sent empty
async def test_send_file_as_document_by_default(): # file in cwd -> fake send_file kwargs force_document True, caption ""
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_tools_messaging.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement these functions in `tools.py`.** Each sending tool follows this pattern: `async with tg.chat(bot) as chat, tg.listen(chat) as col:` → send → `col.after_id = sent.id` → `tg.collect(...)`. Serialize messages with `serialize_message`.

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -m "feat: send_message, send_file, get_messages and wait_for_reply"`

---

### Task 6: Pressing buttons

**Files:**
- Create: `src/tg_bot_tester_mcp/buttons.py`
- Modify: `src/tg_bot_tester_mcp/tools.py` (add `click_button`)
- Test: `tests/test_buttons.py`

**Interfaces:**
- Consumes: `serialize.button_type`, `TelegramSession`, `FakeClient`.
- Produces:
  - `buttons.find_button(msg, label: str | None, row: int | None, col: int | None) -> tuple[TLObject, int, int]`. Exactly one of `label` or (`row` and `col`) must be given, else `invalid_argument`. Label lookup tries an exact match, then a case-insensitive match with surrounding spaces stripped; the first match wins. A miss → `button_not_found` with `available: list[str]` (every label on the message).
  - `buttons.latest_with_buttons(messages: list[Message]) -> Message | None`: the newest incoming message whose markup is `ReplyInlineMarkup` or `ReplyKeyboardMarkup` with rows.
  - `tools.click_button(tg, bot, label=None, row=None, col=None, message_id=None, wait=True, timeout=None)` → `{"clicked", "button": {"text", "type", "row", "col"}, "message_id", "callback_answer", "replies", "edited", "timed_out"}`:
    - Target: `message_id` (`get_messages(ids=...)`; none or outgoing → `message_not_found`), else `latest_with_buttons` over the last 20 messages (none → `button_not_found`, "no message with buttons in the last 20").
    - `callback`: `after_id` = the newest message id in the chat; `listen`; `throttle`; `client(GetBotCallbackAnswerRequest(peer=entity, msg_id=msg.id, data=button.data))`. `BotResponseTimeoutError` → `callback_answer: None`, otherwise `{"text": ans.message, "alert": bool(ans.alert), "url": ans.url}`. Then `collect(expect_count=1, count_edits=True)`.
    - `reply`: `send_text(chat, button.text)` and collect as in `send_message`, with `count_edits=True`.
    - `url` / `web_app`: `clicked: False` plus `url`; `switch_inline`: `clicked: False` plus `query`. Nothing is sent.
    - `request_contact`, `request_location`, `other` → `button_not_supported`, nothing sent.

- [ ] **Step 1: Write the failing tests.**

```python
def test_find_by_label_exact_then_loose(): ...           # " free " finds "Free"
def test_find_by_row_col_zero_based(): ...               # (0, 1) -> second button of first row
def test_out_of_range_lists_labels(): ...                # (5, 0) -> button_not_found, available == ["Free", "Docs"]
def test_missing_label_lists_labels(): ...
def test_needs_exactly_one_way(): ...                    # neither / label+row / row without col -> invalid_argument
def test_latest_with_buttons_picks_newest(): ...
async def test_callback_reports_toast_and_edit():
    # bot msg 10 with callback "Save"; on_request(GetBotCallbackAnswerRequest) -> BotCallbackAnswer(message="Saved", cache_time=0)
    # and emits edit of msg 10 with text "Saved ✓"
    # -> clicked True, callback_answer == {"text": "Saved", "alert": False, "url": None},
    #    [e["text"] for e in edited] == ["Saved ✓"], replies == [], request.data == b"save", request.msg_id == 10
async def test_callback_without_answer(): ...            # handler raises BotResponseTimeoutError -> callback_answer None, clicked True
async def test_reply_keyboard_sends_label(): ...         # keyboard "Settings" -> fake.sent[-1][0] == "Settings"; scripted reply returned
async def test_url_button_not_opened(): ...              # clicked False, url returned, fake.sent and fake.requests empty
async def test_contact_button_refused(): ...             # button_not_supported, nothing sent
async def test_unknown_message_id(): ...                 # message_id=999 -> message_not_found
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_buttons.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `buttons.py` and `tools.click_button`.**

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -m "feat: click_button for callback, reply, url and inline buttons"`

---

### Task 7: assert_reply, get_bot_info and reset_chat

**Files:**
- Modify: `src/tg_bot_tester_mcp/tools.py`
- Test: `tests/test_tools_checks.py`

**Interfaces:**
- Consumes: `TelegramSession`, `serialize_message`, `buttons.latest_with_buttons` (not needed) / `FakeClient`.
- Produces:
  - `tools.check_reply(msg, contains: str | None, regex: str | None, has_buttons: bool | None) -> tuple[bool, str]`. It matches the **plain** text (`msg.message`), not the Markdown. `contains` is a case-sensitive substring; `regex` uses `re.search(..., re.S)`, and an invalid pattern → `invalid_argument`. `has_buttons` compares against whether the message has any rows. With no conditions it passes. The reason is `"all conditions met"`, or each failed condition joined by `"; "`, ending with the actual text (first 200 characters) in quotes.
  - `tools.assert_reply(tg, bot, contains=None, regex=None, has_buttons=None, after_id=None, timeout=None)` → `{"passed", "reason", "matched_message"}`. With `after_id`, it waits like `wait_for_reply` (expect 1) and checks the newest reply; if none comes, `passed: False` with a reason naming the timeout. Without `after_id`, it checks the newest incoming message of the last 20 right away; if there is none, `passed: False`, "no bot message in the chat". `matched_message` is the serialized message checked, or `None`.
  - `tools.get_bot_info(tg, bot)` → `{"id", "username", "name", "about", "description", "commands": [{"command", "description"}]}` from `client(GetFullUserRequest(entity))`: `name` is first plus last name, `about` is `full_user.about`, and `description` and `commands` come from `full_user.bot_info`.
  - `tools.reset_chat(tg, bot, send_start=True)` → `{"deleted_count", "sent_id", "replies", "timed_out"}`. `deleted_count` = `get_messages(entity, limit=0).total` taken before deleting. It sends `DeleteHistoryRequest(peer=entity, max_id=0, just_clear=True, revoke=False)`, repeated while the result's `offset > 0`. Then, if `send_start`, it does the same as `send_message("/start")`. Without it, `sent_id` is `None`, `replies` is `[]` and `timed_out` is `False`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_contains_pass_and_fail_reason():
    ok, why = check_reply(make_message(1, "Hi there"), "Hello", None, None)
    assert not ok and "does not contain 'Hello'" in why and "'Hi there'" in why
def test_regex_and_invalid_regex(): ...       # r"\d+ items" passes on "3 items"; "(" -> invalid_argument
def test_has_buttons(): ...
def test_no_conditions_passes(): ...
def test_matches_plain_text_not_markdown(): ...  # "Hello world" + bold(0,5): contains "Hello world" passes
async def test_assert_reply_waits_after_id(): ...   # reply emitted 0.02s later -> passed, matched_message id
async def test_assert_reply_no_reply(): ...         # timeout 0.2 -> passed False, matched_message None
async def test_assert_reply_newest_without_after_id(): ...
async def test_get_bot_info(): ...  # UserFull with BotInfo(description="Tracks listings", commands=[BotCommand("start", "Start")])
                                    # -> commands == [{"command": "start", "description": "Start"}]
async def test_reset_chat_clears_only_bot_chat_then_starts():
    # history of 4 -> deleted_count 4; the one DeleteHistoryRequest has peer == fake.bot, just_clear True, revoke False;
    # "/start" sent and scripted welcome returned
async def test_reset_chat_without_start(): ...  # fake.sent empty, sent_id None
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_tools_checks.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement the four functions.**

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -m "feat: assert_reply, get_bot_info and reset_chat"`

---

### Task 8: MCP server wiring and the stdio smoke test

**Files:**
- Create: `src/tg_bot_tester_mcp/server.py`
- Test: `tests/test_server_stdio.py`

**Interfaces:**
- Consumes: every `tools.*` function, `guarded`, `load_config`, `TelegramSession`.
- Produces: `server.mcp: MCPServer` (name `"tg-bot-tester-mcp"`, title `"Unofficial Telegram Bot Tester"`, version `__version__`, with short `instructions` describing the reset → act → assert loop) and `server.main() -> None`. `main` configures logging to stderr (INFO, with the `telethon` logger at WARNING), then calls `mcp.run()`. Eight `@mcp.tool()` functions with the spec's names and parameters, each returning `dict[str, Any]` and each with a docstring that says what it does and its defaults. Each body is `return await guarded(lambda: tools.X(_session(), ...), on_logged_out=...)`. `_session()` loads the config on first use (a `config_error` is not cached) and keeps one `TelegramSession`.

- [ ] **Step 1: Write the failing tests.** These start the real server as a subprocess, with `env = {"TG_API_ID": "1", "TG_API_HASH": "x", "TG_ALLOWED_BOTS": "@demo_bot", "TG_SESSION_PATH": str(tmp_path / "none.session")}` and `cwd=tmp_path`.

```python
async def test_every_tool_says_not_logged_in_without_session(tmp_path):
    params = StdioServerParameters(command=sys.executable, args=["-m", "tg_bot_tester_mcp"], env=env, cwd=tmp_path)
    async with Client(params) as c:
        names = {t.name for t in (await c.list_tools()).tools}
        assert names == {"send_message", "click_button", "send_file", "get_messages",
                         "wait_for_reply", "assert_reply", "get_bot_info", "reset_chat"}
        for name, args in MINIMAL_ARGS.items():   # e.g. {"bot": "@demo_bot", "text": "/start"}
            res = await asyncio.wait_for(c.call_tool(name, args), 5)
            assert payload(res)["error"]["code"] == "not_logged_in"
    assert not (tmp_path / "none.session").exists()

async def test_unlisted_bot_refused_over_stdio(tmp_path): ...   # send_message bot "@someone_else" -> bot_not_allowed

def test_stdout_carries_only_protocol(tmp_path):
    # raw subprocess: write initialize (protocolVersion "2025-11-25"), notifications/initialized,
    # tools/call send_message; read stdout until the call's response; every line json.loads()s
    # and has "jsonrpc" == "2.0"
```

`payload(res)` returns `res.structured_content` if set, else `json.loads(res.content[0].text)`.

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_server_stdio.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `server.py`**, plus a minimal `src/tg_bot_tester_mcp/__main__.py` that calls `server.main()` (Task 9 points it at the CLI).

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -m "feat: MCP server over stdio with the eight tools"`

---

### Task 9: CLI with the login subcommand, and the README

**Files:**
- Create: `src/tg_bot_tester_mcp/login.py`, `src/tg_bot_tester_mcp/cli.py`, `README.md`
- Modify: `src/tg_bot_tester_mcp/__main__.py` (call `cli.main()`)
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `load_config(require_bots=False)`, `make_client`, `server.main`.
- Produces:
  - `login.run_login() -> None`. It creates the session's folder with mode `0o700`, runs `client.start()` (which prompts for the phone, the code and the 2FA password itself), and prints `Logged in as <first name> (id <id>). Session saved to <path>` (never the phone number). Then it disconnects and calls `secure_session_file`. Also `login.secure_session_file(path: Path) -> None`, which sets mode `0o600`.
  - `cli.main(argv: list[str] | None = None) -> None`, using argparse with `prog="tg-bot-tester-mcp"`. No subcommand runs `server.main()`; `login` runs `login.run_login()`; `--version` prints `tg-bot-tester-mcp <version>`. A `ToolFailure` from config is printed to stderr as `error: <message>` and exits with status 2.

- [ ] **Step 1: Write the failing tests.**

```python
def test_secure_session_file_owner_only(tmp_path): ...  # mode 0o600 afterwards
def test_no_args_runs_server(monkeypatch): ...         # server.main patched -> called once; run_login not called
def test_login_subcommand(monkeypatch): ...            # main(["login"]) -> run_login called once
def test_version(capsys): ...                          # SystemExit 0; stdout == "tg-bot-tester-mcp 0.1.0\n"
def test_login_without_api_id_exits_2(monkeypatch, capsys, tmp_path): ...  # empty env -> exit 2, "TG_API_ID" in stderr
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_cli.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `login.py`, `cli.py` and `__main__.py`.**

- [ ] **Step 4: Run them to see them pass.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Write `README.md`.** In this order:
  1. The title "Unofficial Telegram Bot Tester", then `tg-bot-tester-mcp` and a one-line summary.
  2. Right below it: "This project uses the Telegram API but is not affiliated with, endorsed by, or sponsored by Telegram."
  3. A hidden `<!-- mcp-name: io.github.artyommargaryan/tg-bot-tester-mcp -->` line on its own.
  4. What it does and why it uses a user account.
  5. **Safety:**
     - use a spare account, not your main one;
     - Telegram may put accounts that use API clients under observation, and may limit or ban accounts that break its terms;
     - only message bots you own or are allowed to test;
     - don't remove the allow-list or the rate limits (the 0.5 s spacing, and no automatic flood-wait retries);
     - the session file gives full access to the account, is kept in your config folder with owner-only permissions, and must never be shared or committed.
  6. **Setup:** get your own API ID and hash at my.telegram.org → API development tools (none ship with the package). Needs `uv`.
  7. **Login:** `TG_API_ID=… TG_API_HASH=… uvx tg-bot-tester-mcp login`. For the test servers, `TG_TEST_DC=true` with a `99966XYYYY` number and the code `XXXXX`.
  8. **Register with Claude Code:** the `claude mcp add tg-bot-tester-mcp … -- uvx tg-bot-tester-mcp` command from the spec, and what `TG_UPLOAD_DIRS` is for.
  9. **Configuration:** a table of all `TG_*` variables.
  10. **Tools:** a table of the tools, and the error codes.
  11. **Example session:** `reset_chat`, then `click_button`, then `assert_reply`, with the JSON each returns.
  12. **Testing loop:** the CLAUDE.md snippet for the bot's repo.
  13. **Development:** `uv sync`, `uv run pytest`.
  14. License: MIT.

- [ ] **Step 6: Commit.** `git commit -m "feat: tg-bot-tester-mcp CLI with login subcommand, and README"`

---

### Task 10: Release files, CI and the secrets check

**Files:**
- Create: `LICENSE`, `CHANGELOG.md`, `server.json`, `.github/workflows/tests.yml`
- Test: `tests/test_release_metadata.py`

**Interfaces:**
- Consumes: `pyproject.toml`, `README.md`, `tg_bot_tester_mcp.__version__`.
- Produces:
  - `LICENSE`: the standard MIT text, "Copyright (c) 2026 Artyom Margaryan".
  - `CHANGELOG.md`: Keep a Changelog format, with `## [0.1.0] - 2026-12-14` listing the tools, the safety defaults and the CLI.
  - `server.json`:
    - `$schema` `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`, `name` `io.github.artyommargaryan/tg-bot-tester-mcp`, `title` "Unofficial Telegram Bot Tester", a `description` of at most 100 characters, `repository` `{url, source: "github"}`, `version` `0.1.0`.
    - One package: `registryType` `pypi`, `registryBaseUrl` `https://pypi.org`, `identifier` `tg-bot-tester-mcp`, `version` `0.1.0`, `runtimeHint` `uvx`, `transport` `{type: stdio}`.
    - Its `environmentVariables`: `TG_API_ID` and `TG_API_HASH` (required, secret), `TG_ALLOWED_BOTS` (required), and `TG_SESSION_PATH` (format `filepath`), `TG_DEFAULT_TIMEOUT` (default `"10"`), `TG_TEST_DC` (choices `true`/`false`, default `false`) and `TG_UPLOAD_DIRS` (all optional).
  - `.github/workflows/tests.yml`:
    - Runs on `push` and `pull_request`, with `permissions: contents: read`.
    - A matrix over Python `3.11`, `3.12`, `3.13` and `3.14`, using `actions/checkout@v7` and `astral-sh/setup-uv@v10`.
    - Steps: `uv sync --locked --python ${{ matrix.python-version }}`, then `uv run pytest -q`, then `uv build`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_versions_agree():          # pyproject version == server.json version == its package version == __version__
def test_server_json_valid():       # jsonschema-validate against the schema file vendored at tests/data/server.schema.json
                                    # (downloaded once from the $schema URL; no network in tests)
def test_readme_proves_ownership(): # f"<!-- mcp-name: {server_json['name']} -->" in README.md
def test_titles_say_unofficial():   # every "Telegram" in server.json title, the MCP server title and the README's first heading
                                    # is preceded by "Unofficial "
def test_gitignore_covers_secrets(): # .env, *.session, *.session-journal lines present
```

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_release_metadata.py -q`. Expected: FAIL.

- [ ] **Step 3: Add the release files** above, including `tests/data/server.schema.json`.

- [ ] **Step 4: Run all tests.** Run: `uv run pytest -q`. Expected: all pass.

- [ ] **Step 5: Build.** Run: `rm -rf dist && uv build && unzip -l dist/*.whl && tar tzf dist/*.tar.gz`. Expected: one wheel and one sdist, with `tg_bot_tester_mcp/*.py` and LICENSE in the wheel's dist-info. No `.env`, `*.session` or `docs/` in either. Then run: `uvx --from dist/*.whl tg-bot-tester-mcp --version`. Expected: `tg-bot-tester-mcp 0.1.0`.

- [ ] **Step 6: Secrets check over the tree and history.** Run: `git log --all -p | grep -nE '[0-9a-f]{32}|\+?[0-9]{10,15}|TG_API_(ID|HASH)=[^.\s]'` and `git log --all --name-only --format= | grep -E '\.session|(^|/)\.env$'`. Expected: no real values. Only placeholders (`...`) and test fakes such as `"123"`/`"abc"`; any hit is either such a placeholder or removed before release.

- [ ] **Step 7: Commit.** `git add -A && git commit -m "chore: license, changelog, MCP Registry entry and CI"` (with `uv.lock` committed for `--locked`).

The acceptance criteria that need a live bot (login reuse, the `/start` reply, the three-part reply, the silent bot, a real callback toast and edit, a reply keyboard) are checked by the owner after logging in, using the README's example session.
