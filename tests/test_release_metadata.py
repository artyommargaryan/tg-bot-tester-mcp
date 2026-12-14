"""Release metadata stays consistent: versions, the MCP Registry entry, titles and ignored secrets."""

import json
import re
import tomllib
from pathlib import Path

import jsonschema

import tg_bot_tester_mcp
from tg_bot_tester_mcp import server

ROOT = Path(__file__).resolve().parent.parent
SERVER_JSON = ROOT / "server.json"


def load_server_json() -> dict:
    return json.loads(SERVER_JSON.read_text())


def test_versions_agree():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    entry = load_server_json()
    assert entry["version"] == version
    assert [p["version"] for p in entry["packages"]] == [version]
    assert tg_bot_tester_mcp.__version__ == version


def test_server_json_valid():
    schema = json.loads((ROOT / "tests" / "data" / "server.schema.json").read_text())
    entry = load_server_json()
    assert entry["$schema"] == "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
    jsonschema.validators.validator_for(schema)(schema).validate(entry)


def test_server_json_points_at_the_pypi_package():
    entry = load_server_json()
    assert entry["name"] == "io.github.artyommargaryan/tg-bot-tester-mcp"
    (package,) = entry["packages"]
    assert package["registryType"] == "pypi" and package["identifier"] == "tg-bot-tester-mcp"
    assert package["transport"] == {"type": "stdio"} and package["runtimeHint"] == "uvx"
    required = {v["name"] for v in package["environmentVariables"] if v.get("isRequired")}
    assert required == {"TG_API_ID", "TG_API_HASH", "TG_ALLOWED_BOTS"}


def test_readme_proves_ownership():
    name = load_server_json()["name"]
    assert f"<!-- mcp-name: {name} -->" in (ROOT / "README.md").read_text()


def test_titles_say_unofficial():
    first_heading = next(
        line for line in (ROOT / "README.md").read_text().splitlines() if line.startswith("# ")
    )
    for title in (load_server_json()["title"], server.SERVER_TITLE, first_heading):
        assert "Telegram" in title
        assert not re.search(r"(?<!Unofficial )Telegram", title), title


def test_readme_says_not_affiliated():
    head = (ROOT / "README.md").read_text()[:800]
    assert "not affiliated with" in head and "Telegram API" in head


def test_gitignore_covers_secrets():
    lines = {line.strip() for line in (ROOT / ".gitignore").read_text().splitlines()}
    assert {".env", "*.session", "*.session-journal"} <= lines


def test_workflow_actions_pinned_by_sha():
    uses = re.findall(r"uses:\s*(\S+)", (ROOT / ".github" / "workflows" / "tests.yml").read_text())
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses
