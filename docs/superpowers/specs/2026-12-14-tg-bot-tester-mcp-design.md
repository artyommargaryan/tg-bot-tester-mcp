# Unofficial Telegram Bot Tester (tg-bot-tester-mcp): design

Dec 14, 2026 · Artyom Margaryan

This is the original spec with the changes agreed on Dec 14 worked in, including the open-source
release. The "Changes from the first draft" section at the end lists them and why.

## Goal

Build a local MCP server, `tg-bot-tester-mcp` (human-readable title: "Unofficial Telegram Bot
Tester"), published as open source on PyPI and the MCP Registry, that lets Claude Code test a Telegram bot end to end
by acting as a real Telegram user. Claude Code calls its tools to message the bot, read the
replies, press buttons and check that the bot behaves correctly.

Telegram does not let one bot message another bot, so the server logs in as a **user account**
through Telegram's user API (MTProto) using the Telethon library. The chain is: Claude Code → MCP
server (stdio) → Telethon user session → Telegram → the bot under test.

In scope: sending text, commands, files and button presses; reading replies, buttons, media and
edits; waiting for replies with timeouts; simple assertions. Out of scope: building or hosting the
bot itself, group-admin features and payments.

## Approaches

- **MCP SDK 2.x with `MCPServer` (chosen).** `mcp` 2.3.0 is current; `FastMCP` was renamed
  `MCPServer` (`from mcp.server.mcpserver import MCPServer`), and importing `mcp.server.fastmcp`
  now raises an error.
- **Pin `mcp<2` and keep `FastMCP`.** Matches the first draft word for word, but builds on the
  previous major version.
- **Bot API instead of a user account.** Ruled out: bots cannot message bots.

## Tech stack and layout

- Python 3.11 or newer
- `mcp` 2.x (official Python SDK, `MCPServer`), stdio transport
- `telethon` 1.x (2.0 is a different, pre-release API)
- `python-dotenv` for config, `pytest` + `pytest-asyncio` for the server's own tests
- Dependencies managed with `uv` (`pyproject.toml`), built with hatchling
- Installed and run with `uvx tg-bot-tester-mcp`; `tg-bot-tester-mcp login` is the login subcommand

```
tg-bot-tester-mcp/
  pyproject.toml        # PyPI metadata, console script tg-bot-tester-mcp
  LICENSE               # MIT
  CHANGELOG.md
  server.json           # MCP Registry entry
  .github/workflows/    # tests on push
  .env.example          # TG_API_ID, TG_API_HASH, TG_SESSION_PATH, TG_ALLOWED_BOTS, ...
  .gitignore            # .env, *.session, *.session-journal
  README.md             # disclaimer, safety, setup, login, registering with Claude Code
  src/tg_bot_tester_mcp/
    cli.py              # `tg-bot-tester-mcp` (server) and `tg-bot-tester-mcp login`
    server.py           # MCPServer app + tool definitions
    client.py           # one shared Telethon client, connect/reconnect
    serialize.py        # Telethon Message -> plain dict
    waiting.py          # wait-for-reply logic
    login.py            # one-time interactive login script
  tests/
```

The builder may add small modules (for example `config.py`, `errors.py`, `tools.py`) where that
keeps `server.py` thin and the tool logic testable without MCP.

Keep a single Telethon client for the whole server process, created lazily on the first tool call.
Never print to stdout outside the MCP protocol: stdout is the transport, so logs go to stderr.

## Configuration and login

All settings come from environment variables. A `.env` file in the working directory is also read,
but only its `TG_*` keys, and real environment variables win. Users supply their own API ID and hash;
none ship with the package.

| Variable | Required | Meaning |
| --- | --- | --- |
| `TG_API_ID` | yes | API ID from my.telegram.org → API development tools |
| `TG_API_HASH` | yes | API hash from the same page |
| `TG_SESSION_PATH` | no | Path to the Telethon session file; default `$XDG_CONFIG_HOME/tg-bot-tester-mcp/tester.session` (`~/.config/...` when unset) |
| `TG_ALLOWED_BOTS` | yes | Comma-separated bot usernames the server may talk to, e.g. `@my_test_bot`. Each must be a valid username; wildcards are refused |
| `TG_DEFAULT_TIMEOUT` | no | Seconds to wait for a reply; default `10` |
| `TG_TEST_DC` | no | `true` to use Telegram's test servers instead of production |
| `TG_UPLOAD_DIRS` | no | Comma-separated folders `send_file` may upload from, in addition to the working directory |

Login happens once, by hand, outside MCP. `tg-bot-tester-mcp login` asks for the phone
number, the code Telegram sends and the 2FA password if there is one, then saves the session file
(readable by the owner only). The MCP server never asks for codes: if the session is missing or
expired, every tool returns a clear error that says to run the login script.

Use a separate Telegram account for testing if possible. The session file gives full access to
that account, so it must be in `.gitignore` and never logged or returned by a tool.

## Tools

Every tool takes `bot` (a username from `TG_ALLOWED_BOTS`) and returns JSON. Tools that send
something also wait for the bot's reply by default, so one call does "send and see what happens".

| Tool | Inputs | Returns | Behavior |
| --- | --- | --- | --- |
| `send_message` | `bot`, `text`, `wait=true`, `timeout?`, `expect_count=1` | `sent_id`, `replies[]`, `timed_out` | Sends text as the user. Commands like `/start` are plain text. With `wait`, collects bot messages that arrive after `sent_id`. |
| `click_button` | `bot`, `label` or `row`+`col`, `message_id?`, `wait=true`, `timeout?` | `clicked`, `callback_answer`, `replies[]`, `edited[]` | Presses a button on `message_id` (default: the bot's latest message with buttons). Inline callback buttons → Telethon `click`; reply-keyboard buttons → send the label as text; URL and web-app buttons → return the URL without opening it. Reports the toast or alert text and any messages the bot edited. |
| `send_file` | `bot`, `path`, `caption?`, `as_photo=false`, `wait=true`, `timeout?` | `sent_id`, `replies[]`, `timed_out` | Uploads a local file. `path` must be inside the working directory or a folder in `TG_UPLOAD_DIRS`. |
| `get_messages` | `bot`, `limit=10`, `after_id?` | `messages[]` | Reads chat history, oldest first, both sides of the chat. |
| `wait_for_reply` | `bot`, `after_id`, `timeout?`, `expect_count=1` | `replies[]`, `timed_out` | Returns bot messages newer than `after_id`, including ones that arrived before the call, and waits for more if needed. For bots that reply slowly or in several parts. |
| `assert_reply` | `bot`, `contains?`, `regex?`, `has_buttons?`, `after_id?`, `timeout?` | `passed`, `reason`, `matched_message` | Checks the newest bot reply against the conditions. Never throws on failure: returns `passed=false` and why. |
| `get_bot_info` | `bot` | `username`, `name`, `description`, `commands[]` | Bot profile and its registered command list (via `GetFullUserRequest`). |
| `reset_chat` | `bot`, `send_start=true` | `deleted_count`, `replies[]` | Clears the chat history on the tester's side only, then optionally sends `/start`, so each test begins clean. |

Messages in every result use one shape:

```json
{
  "id": 1234,
  "date": "2026-12-14T10:15:02Z",
  "from_bot": true,
  "text": "Choose a plan:",
  "buttons": [[{"text": "Free", "type": "callback"}, {"text": "Docs", "type": "url", "url": "https://..."}]],
  "reply_keyboard": false,
  "media": {"type": "photo", "file_name": null, "mime_type": "image/jpeg", "size": 48213},
  "edited": false,
  "reply_to_id": null
}
```

Button `type` is one of `callback`, `url`, `reply`, `switch_inline`, `web_app`, `request_contact`,
`request_location`, `other`. Text keeps Telegram's formatting as Markdown. Truncate any single text
over 4,000 characters and set `"truncated": true`.

**Buttons that are not pressed.** `click_button` returns the URL for `url` and `web_app` buttons
and the query for `switch_inline` buttons, with `clicked: false`. It refuses `request_contact`,
`request_location` and `other` buttons with `button_not_supported`: pressing a contact button
would send the test account's phone number to the bot.

## Behavior rules

**Waiting for replies.** Use a Telethon event handler (`events.NewMessage` and
`events.MessageEdited` from the bot), not polling. Start listening *before* sending, so fast
replies aren't missed. Return once `expect_count` replies have arrived and a quiet period (default
1.5 s) has passed with nothing new from the bot, or at `timeout`, whichever comes first. With the
default `expect_count=1`, a bot that answers in three quick parts still comes back as three
replies. `timed_out` is `true` when fewer than `expect_count` replies arrived.

For `click_button`, a new message and an edit both count, since many bots answer a press by
editing the message. Edits are returned in `edited[]`, new messages in `replies[]`.

`wait_for_reply` starts listening, then reads the history after `after_id`, and merges the two by
message id, so a reply that arrived between a send with `wait=false` and the wait is not missed.

**Timeouts.** No reply in time is a normal result, not an error: return `timed_out: true` with
whatever arrived. Cap any `timeout` at 60 s.

**One test at a time per bot.** Tool calls for the same bot run one after another (a lock per
bot), so two calls running at once don't take each other's replies.

**Errors.** Return a structured error with `code` and `message`, never a stack trace. Codes:

- `not_logged_in`: session missing or expired; tell the user to run the login script
- `bot_not_allowed`: the username isn't in `TG_ALLOWED_BOTS`
- `bot_not_found`: Telegram can't resolve the username
- `button_not_found`: list the labels that do exist
- `button_not_supported`: the button is a contact, location or other kind that isn't pressed
- `flood_wait`: Telegram rate limit; include the seconds to wait and don't retry automatically
  (Telethon's own automatic flood-wait sleeping is turned off: `flood_sleep_threshold=0`)
- `file_not_allowed`: `path` is outside the allowed folders
- `session_in_use`: another process holds the session file (a lock file next to it)
- also `message_not_found`, `file_not_found`, `invalid_argument`, `config_error`, `network_error`,
  `telegram_error`, `internal_error`

**Safety.**

- Only talk to usernames in `TG_ALLOWED_BOTS`. No tool may message people, groups or channels.
- No tool reads other chats or the contact list.
- Never return or log the session string, API hash or phone number.
- Space outgoing messages at least 0.5 s apart to avoid rate limits. This is not configurable.
- `reset_chat` deletes only in the chat with the allowed bot.
- These defaults stay on in the published package: the allow-list is required (the server refuses
  to work without one), the 0.5 s spacing stays, and `flood_wait` is never retried automatically.
- `send_file` never uploads `.env`, `*.session` or `*.session-journal` files, or the configured
  session file, even from an allowed folder.

## Using it from Claude Code

Register the server once (the README must show this):

```bash
claude mcp add tg-bot-tester-mcp \
  -e TG_API_ID=... -e TG_API_HASH=... -e TG_ALLOWED_BOTS=@my_test_bot \
  -- uvx tg-bot-tester-mcp
```

Claude Code starts the server in the bot's project folder, so that is the working directory: files
there can be uploaded, and `TG_UPLOAD_DIRS` adds other folders. The session file lives in the
user's config folder, not in the project, so it can't be committed with the bot's code.

The intended testing loop:

1. Claude Code changes the bot's code and restarts the bot.
2. It calls `reset_chat` so the chat starts clean.
3. It walks through a scenario with `send_message`, `click_button` and `send_file`, checking each
   step with `assert_reply`.
4. When a step fails, it reads the replies, fixes the bot and runs the scenario again.
5. Scenarios that work are turned into Telethon pytest scripts in the bot's repo, so they run
   without MCP and in CI.

Add this to the bot project's CLAUDE.md:

```markdown
After changing bot behavior, test it through the tg-bot-tester-mcp MCP server:
reset_chat, run the affected flow, and assert on the replies.
Turn each working flow into a test in tests/e2e/.
```

**Changes after the final review (Dec 15).** `assert_reply` with `after_id` re-checks on every
new message or edit until the conditions hold or the timeout ends. Service messages never count as
replies. Every Telegram rate-limit error maps to `flood_wait`. A toast-only callback answer counts
as the bot's response. `send_file` refuses `.env`-style files case-insensitively and never treats
the home folder or `/` as an upload root. Only one process may use a session file at a time.

## Publishing as open source

- **Name.** Package, command, MCP server name and repo: `tg-bot-tester-mcp`; Python package
  `tg_bot_tester_mcp`. Telegram's API terms forbid "Telegram" in an app's title unless it is preceded
  by "Unofficial", so the human-readable title is "Unofficial Telegram Bot Tester" and is used only
  as a title (README heading, `server.json` `title`, the MCP server's display title).
- **No secrets in the repo.** `.env`, `*.session` and `*.session-journal` are git-ignored. The repo
  and its history hold no API ID or hash, phone number or session file; users supply their own
  `TG_API_ID` and `TG_API_HASH`.
- **README.** At the top: it uses the Telegram API and is not affiliated with Telegram. A "Safety"
  section: use a spare account; accounts that use API clients may be put under observation by
  Telegram; only message your own bots; don't remove the allow-list or the rate limits. Also setup,
  login, the `claude mcp add` command and an example session. A hidden
  `<!-- mcp-name: io.github.artyommargaryan/tg-bot-tester-mcp -->` line proves PyPI ownership to the
  MCP Registry.
- **License.** MIT (Telethon is MIT too), in `LICENSE`.
- **PyPI.** `pyproject.toml` with name `tg-bot-tester-mcp`, version 0.1.0, description, `license =
  "MIT"`, and the console script `tg-bot-tester-mcp` (no arguments: run the server; `login`: log in).
  Runs with `uvx tg-bot-tester-mcp`. Checked locally with `uv build`; nothing is uploaded.
- **MCP Registry.** `server.json` (schema 2025-12-11), name
  `io.github.artyommargaryan/tg-bot-tester-mcp`, one `pypi` package with `runtimeHint: "uvx"`,
  stdio transport and the `TG_*` variables. Its version matches `pyproject.toml`.
- **CHANGELOG.md** with the 0.1.0 entry.
- **CI.** A GitHub Actions workflow runs the tests on push (and on pull requests) on Python 3.11
  to 3.14, and checks that the package builds.

## Acceptance criteria

- [ ] `tg-bot-tester-mcp login` creates a session file; the server reuses it with no prompts
- [ ] With no session, every tool returns `not_logged_in` instead of hanging
- [ ] `send_message` with `/start` returns the bot's reply in one call
- [ ] A bot that answers in 3 messages returns all 3 when `expect_count=3`
- [ ] A silent bot returns `timed_out: true` within `timeout` + 2 s
- [ ] `click_button` works by label and by row/col, reports the callback toast, and returns edited messages
- [ ] Reply-keyboard buttons are pressed by sending their label
- [ ] Any username not in `TG_ALLOWED_BOTS` is refused with `bot_not_allowed`
- [ ] `send_file` refuses paths outside the allowed folders
- [ ] Nothing is written to stdout except MCP protocol messages
- [ ] Unit tests cover message serialization, the waiting logic (with a fake client) and the allow-list
- [ ] README covers getting the API ID and hash, logging in, registering with Claude Code, and a sample session

Criteria that need a live bot and a logged-in test account are checked by the owner after login;
the builder verifies everything else with unit tests and a stdio smoke test.

## Changes from the first draft

| Change | Why |
| --- | --- |
| `mcp` 2.x `MCPServer` instead of `FastMCP` | `FastMCP` was renamed in `mcp` 2.0; the old import now fails. |
| Telethon pinned to 1.x | 2.0 is a different, pre-release API. |
| New `TG_UPLOAD_DIRS` setting | Lets `send_file` use fixtures outside the working directory. |
| `flood_sleep_threshold=0` | Telethon otherwise sleeps through flood waits under 60 s, which is an automatic retry. |
| Contact, location and other buttons refused with `button_not_supported` | Pressing a contact button sends the test account's phone number to the bot. |
| Waiting returns after `expect_count` replies plus a quiet period | Defines how `expect_count` and the quiet period work together. |
| Edits count as replies for `click_button` | Bots often answer a press by editing the message, not by sending one. |
| `wait_for_reply` also reads history after `after_id` | Replies that arrived before the call are not missed. |
| A lock per bot | Tool calls running at once would otherwise take each other's replies. |
| Renamed to `tg-bot-tester-mcp`, title "Unofficial Telegram Bot Tester" | Telegram's API terms on app titles; open-source release. |
| Run with `uvx tg-bot-tester-mcp`, login as `tg-bot-tester-mcp login` | Installable from PyPI without cloning. |
| Session file defaults to the user's config folder | Under `uvx` the working directory is the bot's repo; a session file there could be committed. |
| `.env` read for `TG_*` keys only | Under `uvx` the working directory's `.env` belongs to the bot and holds its own secrets. |
| Allow-list entries must be valid usernames; no wildcards | The allow-list stays required and can't be switched off. |
| `send_file` never uploads `.env` or session files | The working directory may hold them. |
