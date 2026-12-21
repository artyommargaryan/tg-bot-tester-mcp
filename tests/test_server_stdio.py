"""Start the real server as a subprocess and talk MCP to it over stdio."""

import asyncio
import json
import os
import subprocess
import sys
import threading

from mcp import Client
from mcp.client.stdio import StdioServerParameters

TOOLS = {
    "send_message": {"bot": "@demo_bot", "text": "/start"},
    "click_button": {"bot": "@demo_bot", "label": "OK"},
    "send_file": {"bot": "@demo_bot", "path": "a.txt"},
    "get_messages": {"bot": "@demo_bot"},
    "wait_for_reply": {"bot": "@demo_bot", "after_id": 1},
    "assert_reply": {"bot": "@demo_bot"},
    "get_bot_info": {"bot": "@demo_bot"},
    "reset_chat": {"bot": "@demo_bot"},
}


def server_env(tmp_path) -> dict[str, str]:
    return {
        "TG_API_ID": "1",
        "TG_API_HASH": "x",
        "TG_ALLOWED_BOTS": "@demo_bot",
        "TG_SESSION_PATH": str(tmp_path / "none.session"),
    }


def params(tmp_path) -> StdioServerParameters:
    (tmp_path / "a.txt").write_text("a")
    return StdioServerParameters(
        command=sys.executable, args=["-m", "tg_bot_tester_mcp"], env=server_env(tmp_path), cwd=tmp_path
    )


def payload(res) -> dict:
    if res.structured_content is not None:
        return res.structured_content
    return json.loads(res.content[0].text)


async def test_every_tool_says_not_logged_in_without_session(tmp_path):
    async with Client(params(tmp_path)) as client:
        listed = await client.list_tools()
        assert {t.name for t in listed.tools} == set(TOOLS)
        for name, args in TOOLS.items():
            res = await asyncio.wait_for(client.call_tool(name, args), 5)
            assert payload(res)["error"]["code"] == "not_logged_in", name
    assert not (tmp_path / "none.session").exists()


async def test_unlisted_bot_refused_over_stdio(tmp_path):
    async with Client(params(tmp_path)) as client:
        res = await client.call_tool("send_message", {"bot": "@someone_else", "text": "hi"})
        assert payload(res)["error"]["code"] == "bot_not_allowed"


async def test_server_identifies_itself(tmp_path):
    async with Client(params(tmp_path)) as client:
        info = client.server_info
        assert info is not None
        assert info.name == "tg-bot-tester-mcp" and info.title == "Unofficial Telegram Bot Tester"


def test_stdout_carries_only_protocol(tmp_path):
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "smoke", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "send_message", "arguments": {"bot": "@demo_bot", "text": "/start"}}},
    ]
    proc = subprocess.Popen(
        [sys.executable, "-m", "tg_bot_tester_mcp"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        # Windows can't start networking without SYSTEMROOT, so keep it; Linux and macOS don't set it.
        cwd=tmp_path, env={**{k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ},
                           **server_env(tmp_path), "PATH": ""},
    )
    watchdog = threading.Timer(30, proc.kill)
    watchdog.start()
    try:
        # Keep stdin open until the tool call is answered: EOF makes the server shut down.
        proc.stdin.write("".join(json.dumps(r) + "\n" for r in requests))
        proc.stdin.flush()
        messages = []
        while not any(m.get("id") == 2 for m in messages):
            line = proc.stdout.readline()
            if not line:
                proc.wait(timeout=10)
                raise AssertionError(f"server closed stdout before answering; its stderr:\n{proc.stderr.read()}")
            if line.strip():
                messages.append(json.loads(line))  # every stdout line must be JSON-RPC
    finally:
        watchdog.cancel()
        proc.stdin.close()
        proc.wait(timeout=10)
        proc.stdout.close()
        proc.stderr.close()
    assert all(m.get("jsonrpc") == "2.0" for m in messages)
    call = next(m for m in messages if m.get("id") == 2)
    assert "not_logged_in" in json.dumps(call["result"])
