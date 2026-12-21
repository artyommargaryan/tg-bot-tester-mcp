# Unofficial Telegram Bot Tester

**tg-bot-tester-mcp** is an MCP server that lets an AI coding agent such as Claude Code test your
Telegram bot end to end, acting as a real Telegram user.

> This project uses the Telegram API but is not affiliated with, endorsed by, or sponsored by
> Telegram. "Telegram" is a trademark of its owners.

<!-- mcp-name: io.github.artyommargaryan/tg-bot-tester-mcp -->

## What it does

Telegram doesn't let one bot message another, so this server logs in as a **user account**
through Telegram's user API (MTProto, via [Telethon](https://codeberg.org/Lonami/Telethon)). Your
agent calls its tools to message your bot, press its buttons, upload files, read the replies, and
check that the bot behaves correctly:

```
Claude Code ──MCP (stdio)──▶ tg-bot-tester-mcp ──Telethon user session──▶ Telegram ──▶ your bot
```

A typical loop: the agent changes your bot's code and restarts it, calls `reset_chat`, walks
through a flow with `send_message` and `click_button`, and checks each step with `assert_reply`.

## Safety

Read this before you log in.

- **Use a spare Telegram account, not your main one.** The session file gives full access to the
  account it belongs to.
- **Telegram watches accounts that use API clients.** Under Telegram's
  [API Terms of Service](https://core.telegram.org/api/terms), accounts that log in through API
  clients may be put under observation, and accounts that break the terms may be limited or
  banned. Use this tool for testing, at a human pace.
- **Only message bots you own or are allowed to test.** The server only talks to the usernames in
  `TG_ALLOWED_BOTS`, and only to bots. It never messages people, groups or channels, and never
  reads other chats or your contacts.
- **Don't remove the allow-list or the rate limits.** The allow-list is required. Outgoing
  messages are spaced at least 0.5 s apart. When Telegram asks the client to wait (a flood wait),
  the server reports `flood_wait` and never retries on its own. These defaults protect the account.
- **Keep the session file private.** By default it lives at
  `~/.config/tg-bot-tester-mcp/tester.session`, readable only by you. Never commit it or share it.
  `send_file` refuses to upload `.env`-style files (`.env`, `.env.*`, `.envrc`, `*.env`) and session
  files, and it never treats your home folder or `/` as an allowed folder.
- **One process per session file.** A second server or login using the same session file gets a
  `session_in_use` error. To run several at once, give each its own `TG_SESSION_PATH` and log in
  for each.

## Setup

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and git. The tester isn't on
   PyPI: uv installs it straight from this repository, at a release tag such as `v0.1.0`.
2. Get your **own** API ID and API hash: log in at [my.telegram.org](https://my.telegram.org), open
   *API development tools*, and create an app. None ship with this package.
3. Put your settings in a file only you can read (next section).
4. Log in once.
5. Register the server with Claude Code.

## Settings file

Create the folder, then create `~/.config/tg-bot-tester-mcp/.env` in it with your editor:

```bash
mkdir -p -m 700 ~/.config/tg-bot-tester-mcp
```

```
TG_API_ID=123456
TG_API_HASH=your_api_hash
TG_ALLOWED_BOTS=@my_test_bot
```

Then make it readable only by you:

```bash
chmod 600 ~/.config/tg-bot-tester-mcp/.env
```

The login and the server both read it through uv's `--env-file` option. This keeps the API hash
out of your shell history and out of Claude Code's config. All settings are listed under
[Configuration](#configuration).

## Log in (once)

```bash
uvx --env-file ~/.config/tg-bot-tester-mcp/.env \
  --from git+https://github.com/artyommargaryan/tg-bot-tester-mcp@v0.1.0 tg-bot-tester-mcp login
```

It asks for the phone number of your spare account, the code Telegram sends to it, and the
two-step verification password if the account has one. It then saves the session file. The MCP
server reuses that file and never asks for codes. If the session expires or is revoked, every tool
returns `not_logged_in`; run the login again.

**Telegram's test servers:** add `TG_TEST_DC=true` to the settings file. Test accounts use phone
numbers of the form `99966XYYYY` (here X is the data-center number, `2`, and YYYY are any digits).
The login code is that DC number repeated five times: `22222`.

## Register with Claude Code

Run this in your bot's project folder:

```bash
claude mcp add tg-bot-tester-mcp -- \
  uvx --env-file ~/.config/tg-bot-tester-mcp/.env \
  --from git+https://github.com/artyommargaryan/tg-bot-tester-mcp@v0.1.0 tg-bot-tester-mcp
```

That makes the server available to Claude sessions started in that folder. To make it available
in every project, add `--scope user` after `claude mcp add`. Start a new Claude session and run
`/mcp` to check that it's connected.

The `@v0.1.0` at the end of the `--from` URL pins the version. To update, change it to a newer
release tag (see [Tags](https://github.com/artyommargaryan/tg-bot-tester-mcp/tags)) and
run `claude mcp add` again, after `claude mcp remove tg-bot-tester-mcp`.

You can pass the settings with `-e` instead of a file, but then Claude Code stores them, API hash
included, in its own config:

```bash
claude mcp add tg-bot-tester-mcp \
  -e TG_API_ID=123456 -e TG_API_HASH=your_api_hash -e TG_ALLOWED_BOTS=@my_test_bot \
  -- uvx --from git+https://github.com/artyommargaryan/tg-bot-tester-mcp@v0.1.0 tg-bot-tester-mcp
```

Claude Code starts the server in your bot's project folder, so that folder is the working
directory. `send_file` can upload files from there, unless the working directory is your home
folder or `/`. To allow other folders, such as shared fixtures, add them to `TG_UPLOAD_DIRS`.

Then add this to your bot project's `CLAUDE.md`. It assumes the tester uses a spare test account:

```markdown
After changing bot behavior, test it through the tg-bot-tester-mcp MCP server:
reset_chat, run the affected flow, and assert on the replies.
Turn each working flow into a test in tests/e2e/.
```

If the tester is logged in with a real account, leave out `reset_chat`: it deletes that
account's whole chat with the bot.

## Configuration

Settings come from environment variables. With `--env-file <file>`, `uvx` and `uv run` load
them from a file, as in [Settings file](#settings-file). A `.env` file in the working directory is
also read, but only its `TG_*` keys, and real environment variables win.

| Variable | Required | Meaning |
| --- | --- | --- |
| `TG_API_ID` | yes | Your API ID from my.telegram.org |
| `TG_API_HASH` | yes | Your API hash from the same page |
| `TG_ALLOWED_BOTS` | yes | Comma-separated bot usernames the server may talk to, e.g. `@my_test_bot` (no wildcards) |
| `TG_SESSION_PATH` | no | Session file; default `$XDG_CONFIG_HOME/tg-bot-tester-mcp/tester.session` (or `~/.config/...`) |
| `TG_DEFAULT_TIMEOUT` | no | Seconds to wait for a reply; default `10`, capped at `60` |
| `TG_TEST_DC` | no | `true` to use Telegram's test servers |
| `TG_UPLOAD_DIRS` | no | Comma-separated folders `send_file` may upload from, besides the working directory |

## Tools

Every tool takes `bot` (a username from `TG_ALLOWED_BOTS`) and returns JSON. Tools that send
something also wait for the reply by default. They return once `expect_count` replies have
arrived and 1.5 s have passed with nothing new, or at the timeout. A timeout is a normal result
(`timed_out: true`), not an error.

| Tool | What it does |
| --- | --- |
| `send_message(bot, text, wait=true, timeout?, expect_count=1)` | Sends text (commands like `/start` too); returns `sent_id`, `replies[]`, `timed_out`. |
| `click_button(bot, label` or `row`+`col, message_id?, wait=true, timeout?)` | Presses a button on `message_id`, or on the bot's latest message with buttons. `row` and `col` are 0-based. Callback buttons report the toast or alert in `callback_answer`, and return new `replies[]` and `edited[]` messages. Reply-keyboard buttons send their label and report replies and edits too. URL and web-app buttons return the URL without opening it. Switch-inline buttons return their query without pressing it. Contact and location buttons, and callback buttons that need the account's two-step password, are refused (`button_not_supported`). |
| `send_file(bot, path, caption?, as_photo=false, wait=true, timeout?)` | Uploads a file from an allowed folder. |
| `get_messages(bot, limit=10, after_id?)` | Reads the chat, oldest first, both sides of the chat. |
| `wait_for_reply(bot, after_id, timeout?, expect_count=1)` | Returns bot messages newer than `after_id`, including ones that already arrived. |
| `assert_reply(bot, contains?, regex?, has_buttons?, after_id?, timeout?)` | Checks the newest bot reply; returns `passed`, `reason`, `matched_message`. With `after_id` it re-checks on every new message or edit until the conditions hold or the timeout ends, so a "Loading…" placeholder that is edited into the answer later still passes. |
| `get_bot_info(bot)` | Returns the bot's name, about text, description, commands and `menu_button` (the button next to the text field, such as a Mini App). |
| `reset_chat(bot, send_start=true)` | Deletes the **entire** chat history with the bot on the tester's side (the bot keeps its copy), then sends `/start`. On a real account this loses its real history with the bot. |

Each message comes back in one shape:

```json
{
  "id": 1234,
  "date": "2026-12-14T10:15:02Z",
  "from_bot": true,
  "text": "Choose a plan:",
  "buttons": [[{"text": "Free", "type": "callback"}, {"text": "Docs", "type": "url", "url": "https://..."}]],
  "reply_keyboard": false,
  "media": null,
  "edited": false,
  "reply_to_id": null
}
```

Text keeps Telegram's formatting as Markdown and is cut at 4,000 characters (`"truncated": true`).
`assert_reply`'s `contains` and `regex` check the text without the Markdown markers. Rich messages,
sent with the Bot API's `sendRichMessage`, carry `"rich": true` (other messages have no `rich` key),
and their blocks are flattened to plain text: one line per block, table cells joined by ` | `, and
list items as `- item` or `1. item`.
Service messages, such as "pinned a message", carry a `"service"` field (e.g. `"pin_message"`) and
never count as replies.

Errors come back as `{"error": {"code": ..., "message": ...}}`. The codes are:

- `not_logged_in`: run the login.
- `session_in_use`: another process is using the session file.
- `bot_not_allowed`: the bot isn't in `TG_ALLOWED_BOTS`, or the username isn't a bot.
- `bot_not_found`.
- `button_not_found`: the error lists the labels that do exist.
- `button_not_supported`.
- `message_not_found`.
- `flood_wait`: includes `seconds`. Covers every Telegram rate limit, and is never retried automatically.
- `file_not_allowed`, `file_not_found`.
- `invalid_argument`.
- `config_error`.
- `network_error`.
- `telegram_error`.
- `internal_error`.

## Example session

```text
> reset_chat(bot="@my_test_bot")
{"deleted_count": 12, "sent_id": 2001, "timed_out": false,
 "replies": [{"id": 2002, "from_bot": true, "text": "Welcome! Choose a plan:",
              "buttons": [[{"text": "Free", "type": "callback"}, {"text": "Pro", "type": "callback"}]], ...}]}

> click_button(bot="@my_test_bot", label="Pro")
{"clicked": true, "button": {"text": "Pro", "type": "callback", "row": 0, "col": 1},
 "message_id": 2002, "callback_answer": {"text": "Pro selected", "alert": false, "url": null},
 "replies": [], "timed_out": false,
 "edited": [{"id": 2002, "text": "You picked **Pro**. Pay now?", "edited": true, ...}]}

> assert_reply(bot="@my_test_bot", contains="You picked Pro", has_buttons=false)
{"passed": true, "reason": "all conditions met", "matched_message": {"id": 2002, ...}}
```

## Development

```bash
uv sync
uv run pytest
uv build
```

The tests use a scripted fake Telegram client, so they need no account or network.

## License

MIT. See [LICENSE](LICENSE). Telethon is MIT-licensed too.
