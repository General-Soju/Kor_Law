"""All configuration IO is isolated; every installer subprocess is mocked."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import tomlkit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import integrations as api


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("BIMON_INTEGRATION_HOME", str(tmp_path / "isolated"))
    for env in ("APPDATA", "LOCALAPPDATA", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME", "ProgramFiles", "ProgramW6432"):
        monkeypatch.setenv(env, str(tmp_path / "live-do-not-touch"))
    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected subprocess or host PATH lookup")
    monkeypatch.setattr(api.subprocess, "run", forbidden)
    monkeypatch.setattr(api.shutil, "which", forbidden)
    yield
    assert not (tmp_path / "live-do-not-touch").exists()


def seed(client, doc):
    path = api._config(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomlkit.dumps(doc) if path.suffix == ".toml" else json.dumps(doc), encoding="utf-8")
    return path


def own(**extra):
    exe, args = api.command()
    return {"command": exe, "args": args, **extra}


def test_invocation(monkeypatch, tmp_path):
    assert api.command() == (sys.executable, [str(Path(api.__file__).resolve().parents[1] / "main.py"), "mcp"])
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "BimOn-Law.exe"))
    assert api.command() == (str(tmp_path / "BimOn-Law-MCP.exe"), ["mcp"])


@pytest.mark.parametrize("name", ["BimOn-Code", "BimOn-Law"])
def test_metadata_transition(name, monkeypatch):
    monkeypatch.setattr(api.paths, "APP_NAME", name)
    assert api.register("claude-code").startswith("Registered")
    assert "BimOn-Law" in api._read(api._config("claude-code"))[1]["mcpServers"]


@pytest.mark.parametrize("client", list(api._LABELS))
def test_roundtrip_preserves_settings_backup_and_noop(client):
    key = "mcp_servers" if client.startswith("codex") else "mcpServers"
    original = {"theme": "dark", key: {"other": {"command": "other", "args": ["serve"]}}}
    path = seed(client, original)
    raw = path.read_bytes()
    assert api.register(client).startswith("Registered")
    backups = list(path.parent.glob("*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes() == raw
    assert next(c for c in api.clients() if c["id"] == client)["registered"]
    assert api.register(client) == "Already registered."
    assert len(list(path.parent.glob("*.bak"))) == 1
    assert api.register(client, remove=True).startswith("Unregistered")
    assert api._read(path)[1] == original
    assert api.register(client, remove=True) == "No owned registration to remove."


@pytest.mark.parametrize("client", ["claude-code", "codex-cli"])
@pytest.mark.parametrize("content", ["", "{broken", "[]", "mcp_servers = 42"])
def test_malformed_not_overwritten(client, content):
    path = api._config(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    # Empty TOML is valid, unlike empty JSON; [] is a valid TOML table header? No.
    if client == "codex-cli" and content == "":
        return
    raw = path.read_bytes()
    assert api.register(client).startswith("Error")
    assert api.register(client, True).startswith("Error")
    assert path.read_bytes() == raw
    assert not list(path.parent.glob("*.bak"))


@pytest.mark.parametrize("content", ['{"mcpServers": []}', '{"x":1,"x":2}', '{"x":NaN}'])
def test_invalid_json_shapes_and_duplicates(content):
    path = seed("gemini-cli", {})
    path.write_text(content, encoding="utf-8")
    assert api.register("gemini-cli").startswith("Error")
    assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize("entry", [own(command="other.exe"), own(args=["wrong"]), own(url="https://example.com"), own(type="http"), None])
def test_foreign_named_entry_never_changed(entry):
    path = seed("claude-code", {"mcpServers": {"BimOn-Law": entry}})
    raw = path.read_bytes()
    assert api.register("claude-code").startswith("Error")
    assert api.register("claude-code", True).startswith("No owned")
    assert path.read_bytes() == raw


@pytest.mark.parametrize("client", ["claude-code", "codex-cli"])
def test_legacy_owned_migration_and_foreign_preservation(client):
    key = "mcp_servers" if client.startswith("codex") else "mcpServers"
    path = seed(client, {key: {"BimOn-Code": own(env={"KEEP": "yes"})}})
    assert api.register(client).startswith("Registered")
    servers = api._read(path)[1][key]
    assert "BimOn-Code" not in servers
    assert servers["BimOn-Law"]["env"]["KEEP"] == "yes"
    seed(client, {key: {"BimOn-Code": {"command": "foreign"}}})
    api.register(client)
    api.register(client, True)
    assert api._read(path)[1][key] == {"BimOn-Code": {"command": "foreign"}}


def test_toml_comments_and_shared_config():
    path = seed("codex-cli", {})
    original = '# top comment\nmodel = "keep" # inline\n\n[mcp_servers.other]\n# other server\ncommand = "unchanged"\n'
    path.write_text(original, encoding="utf-8")
    assert api._config("codex-desktop") == path
    api.register("codex-desktop")
    assert original in path.read_text(encoding="utf-8")
    assert all(c["registered"] for c in api.clients() if c["id"].startswith("codex"))
    api.register("codex-cli", True)
    assert original in path.read_text(encoding="utf-8")


def test_discovery_readonly_and_isolated():
    home = api._home()
    rows = api.clients()
    assert not home.exists()
    assert len(rows) == 5
    assert "gemini-desktop" not in {r["id"] for r in rows}
    assert all(set(r) == {"id", "label", "detected", "registered", "detail", "installable"} for r in rows)
    assert all(not r["detected"] and not r["registered"] for r in rows)
    assert api._config("claude-desktop").is_relative_to(home / "AppData/Roaming")
    assert api._config("gemini-cli") == home / ".gemini/settings.json"
    binary = home / "bin/codex.cmd"
    binary.parent.mkdir(parents=True)
    binary.touch()
    rows = {r["id"]: r for r in api.clients()}
    assert rows["codex-cli"]["detected"]
    assert not rows["codex-desktop"]["detected"]


def test_detection_is_not_registration():
    api.register("claude-code")
    row = next(r for r in api.clients() if r["id"] == "claude-code")
    assert row["registered"] and not row["detected"]


def test_missing_unregister_does_not_create_directory():
    assert api.register("claude-code", True).startswith("No owned")
    assert not api._home().exists()


def test_failed_atomic_replace_retains_original(monkeypatch):
    path = seed("claude-code", {"setting": 1})
    raw = path.read_bytes()
    def fail(*args):
        raise PermissionError("locked")
    monkeypatch.setattr(api.os, "replace", fail)
    assert api.register("claude-code").startswith("Error")
    assert path.read_bytes() == raw
    assert not list(path.parent.glob("*.tmp"))
    assert next(path.parent.glob("*.bak")).read_bytes() == raw


def test_concurrent_edit_detected():
    path = seed("claude-code", {"x": 1})
    raw = path.read_bytes()
    path.write_text('{"x":2}', encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        api._write(path, raw, '{}')
    assert path.read_text() == '{"x":2}'


def test_unknown_and_isolated_install():
    assert api.register("gemini-desktop").startswith("Error")
    assert api.install("unknown").startswith("Error")
    assert api.install("codex-cli").startswith("Error: installation blocked")


def test_install_prerequisites_and_manual(monkeypatch):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: None)
    assert api.install("gemini-cli").startswith("Error: Requires")
    assert api.install("claude-code").startswith("Error: Requires WinGet")
    assert api.install("claude-desktop").startswith("Error: Requires WinGet")
    assert "Manual" in api.install("codex-desktop")


@pytest.mark.parametrize("client, package", [("claude-desktop", "Anthropic.Claude"), ("claude-code", "Anthropic.ClaudeCode"), ("codex-cli", "@openai/codex"), ("gemini-cli", "@google/gemini-cli")])
@pytest.mark.parametrize("outcome", ["ok", "failure", "timeout", "oserror"])
def test_install_only_selected_bounded_mocked(client, package, outcome, monkeypatch):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: name + ".exe")
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["shell"] is False and 0 < kwargs["timeout"] <= 300
        assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if argv[-1] == "--version":
            return subprocess.CompletedProcess(argv, 0, "v24.0.0", "")
        assert package in argv
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if outcome == "oserror":
            raise OSError("missing")
        return subprocess.CompletedProcess(argv, 1 if outcome == "failure" else 0, "", "failure")
    monkeypatch.setattr(api.subprocess, "run", run)
    message = api.install(client)
    assert ("completed" if outcome == "ok" else "timed out" if outcome == "timeout" else "failed") in message
    assert message.startswith("Error:") == (outcome != "ok")
    assert len(calls) == (1 if client.startswith("claude-") else 2)
    if client.startswith("claude-"):
        assert calls[0] == ["winget.exe", "install", "--id", package, "--exact", "--source", "winget", "--silent", "--disable-interactivity"]


def test_old_node_blocks_install(monkeypatch):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: name + ".exe")
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "v18.0.0", "")
    monkeypatch.setattr(api.subprocess, "run", run)
    assert "requires Node.js >= 20" in api.install("gemini-cli")
    assert len(calls) == 1


@pytest.mark.parametrize("beside", ["npm", "node"])
@pytest.mark.parametrize("client,package", [("codex-cli", "@openai/codex"), ("gemini-cli", "@google/gemini-cli")])
def test_windows_npm_cmd_uses_node_script(beside, client, package, monkeypatch, tmp_path):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    # Spaces, Unicode and shell metacharacters remain literal list arguments.
    npm = tmp_path / "npm 한글 & tools" / "npm.cmd"
    node = tmp_path / "Node Programs" / "node.exe"
    script = (npm if beside == "npm" else node).parent / "node_modules/npm/bin/npm-cli.js"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(api, "_which", lambda name: str({"npm": npm, "node": node}[name]))
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["shell"] is False
        assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.CompletedProcess(argv, 0, "v24.0.0", "")
    monkeypatch.setattr(api.subprocess, "run", run)
    assert api.install(client).startswith("Installation completed")
    assert calls == [[str(node), "--version"], [str(node), str(script), "install", "--global", package]]


def test_windows_npm_missing_script_fails_without_subprocess(monkeypatch, tmp_path):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: str(tmp_path / ("npm.cmd" if name == "npm" else "node.exe")))
    assert api.install("gemini-cli").startswith("Error: Cannot locate npm-cli.js")
    assert api._plan("gemini-cli")[0] is None


def test_desktop_plan_discovery_requires_winget():
    binary = api._home() / "bin/winget.exe"
    binary.parent.mkdir(parents=True)
    binary.touch()
    rows = {row["id"]: row for row in api.clients()}
    assert rows["claude-desktop"]["installable"]
    assert not rows["codex-desktop"]["installable"]
    assert "Anthropic.Claude" in rows["claude-desktop"]["detail"]


def test_actual_legacy_executable_in_same_directory_is_preserved(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "BimOn-Law.exe"))
    legacy = {"command": str(tmp_path / "BimOn-Code.exe"), "args": ["mcp"]}
    path = seed("claude-code", {"mcpServers": {"BimOn-Code": legacy}})
    assert not api._owned(legacy)
    api.register("claude-code")
    api.register("claude-code", remove=True)
    assert api._read(path)[1]["mcpServers"] == {"BimOn-Code": legacy}


def test_prerequisite_isolation_and_missing_winget(monkeypatch):
    assert api.install_prerequisites().startswith("Error: prerequisite installation blocked")
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: None)
    assert api.install_prerequisites().startswith("Error: Requires WinGet")


@pytest.mark.parametrize("outcome", ["ok", "failure", "timeout", "oserror"])
def test_explicit_prerequisite_install_bounded_hidden(outcome, monkeypatch):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: "winget.exe" if name == "winget" else None)
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["shell"] is False
        assert kwargs["timeout"] == 300
        assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
        assert argv == ["winget.exe", "install", "--id", "OpenJS.NodeJS.LTS", "--exact", "--source", "winget", "--scope", "machine", "--silent", "--disable-interactivity", "--accept-package-agreements", "--accept-source-agreements"]
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(argv, 300)
        if outcome == "oserror":
            raise OSError("denied")
        return subprocess.CompletedProcess(argv, 0 if outcome == "ok" else 1, "", "denied")
    monkeypatch.setattr(api.subprocess, "run", run)
    result = api.install_prerequisites()
    assert result.startswith("Error:") == (outcome != "ok")
    assert ("completed" if outcome == "ok" else "timed out" if outcome == "timeout" else "failed") in result
    assert len(calls) == 1


def test_prerequisite_never_implicitly_installed(monkeypatch):
    def forbidden():
        raise AssertionError("Prerequisites require an explicit action")
    monkeypatch.setattr(api, "install_prerequisites", forbidden)
    assert "node-lts" not in {r["id"] for r in api.clients()}
    assert api.register("claude-code").startswith("Registered")
    assert api.register("node-lts").startswith("Error:")
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    monkeypatch.setattr(api, "_which", lambda name: None)
    assert api.install("gemini-cli").startswith("Error:")
    assert api.install("node-lts").startswith("Error:")


@pytest.mark.parametrize("name,relative", [
    ("node", "ProgramFiles/nodejs/node.exe"),
    ("npm", "ProgramFiles/nodejs/npm.cmd"),
    ("npm", "AppData/Roaming/npm/npm.cmd"),
    ("claude", "AppData/Roaming/npm/claude.cmd"),
    ("codex", "AppData/Roaming/npm/codex.cmd"),
    ("gemini", "AppData/Roaming/npm/gemini.cmd"),
])
def test_fallback_discovery_isolated(name, relative):
    assert api._which(name) is None
    target = api._home() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch()
    assert api._which(name) == str(target)
    assert api._which("../node") is None


def test_new_node_discovered_without_path_restart(monkeypatch, tmp_path):
    monkeypatch.delenv("BIMON_INTEGRATION_HOME")
    program_files = tmp_path / "Program Files"
    roaming = tmp_path / "Roaming"
    monkeypatch.setenv("ProgramFiles", str(program_files))
    monkeypatch.setenv("ProgramW6432", str(program_files))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setattr(api.shutil, "which", lambda name: None)
    assert api._which("node") is None
    node = program_files / "nodejs/node.exe"
    npm = program_files / "nodejs/npm.cmd"
    script = program_files / "nodejs/node_modules/npm/bin/npm-cli.js"
    for path in (node, npm, script, roaming / "npm/codex.cmd"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert api._which("node") == str(node)
    assert api._which("npm") == str(npm)
    assert api._which("codex") == str(roaming / "npm/codex.cmd")
    original_path = os.environ.get("PATH", "")
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        if argv[-1] != "--version":
            assert kwargs["env"]["PATH"] == str(node.parent) + os.pathsep + original_path
        return subprocess.CompletedProcess(argv, 0, "v24.0.0", "")
    monkeypatch.setattr(api.subprocess, "run", run)
    assert api.install("codex-cli").startswith("Installation completed")
    assert calls[-1] == [str(node), str(script), "install", "--global", "@openai/codex"]
    assert os.environ.get("PATH", "") == original_path
    monkeypatch.setattr(api.shutil, "which", lambda name: "preferred-path.exe")
    assert api._which("node") == "preferred-path.exe"
