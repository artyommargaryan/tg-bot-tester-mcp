# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-21

First release of the Unofficial Telegram Bot Tester.

### Added

- MCP server over stdio, run with
  `uvx --from git+https://github.com/artyommargaryan/tg-bot-tester-mcp@v0.1.0 tg-bot-tester-mcp`
  (see the README for the settings file, login and `claude mcp add`).
- `tg-bot-tester-mcp login`: one-time interactive login that saves an owner-only session file in
  the user's config folder.
- Tools: `send_message`, `click_button`, `send_file`, `get_messages`, `wait_for_reply`,
  `assert_reply`, `get_bot_info` and `reset_chat`.
- Waiting for replies with event handlers: returns after the expected replies plus 1.5 s of
  quiet, or at the timeout (capped at 60 s); edits are reported, and missed updates are recovered
  from the history.
- Structured errors with codes (`not_logged_in`, `bot_not_allowed`, `flood_wait`, ...), never a
  stack trace.
- Safety defaults: a required allow-list of bot usernames (bots only, no wildcards), 0.5 s
  between outgoing messages, no automatic flood-wait retries, contact and location buttons
  refused, `.env`-style and session files never uploaded, the home folder or `/` never an upload
  root, and the session file owner-only from the moment it is created.
- `assert_reply` with `after_id` re-checks on every new message or edit until the conditions hold
  or the timeout ends, so placeholders edited into the answer later still pass.
- A lock file per session: a second process using the same session file gets `session_in_use`.
- Service messages (pins and the like) are marked and never count as replies.
- Rich messages (the Bot API's `sendRichMessage`) are flattened to plain text and marked `"rich": true`.
- `get_bot_info` reports the bot's menu button, such as a Mini App.
- Support for Telegram's test servers (`TG_TEST_DC=true`).
- `server.json` for the MCP Registry.

[0.1.0]: https://github.com/artyommargaryan/tg-bot-tester-mcp/releases/tag/v0.1.0
