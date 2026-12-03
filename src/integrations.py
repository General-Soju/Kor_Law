"""Explicit, per-client MCP configuration and optional installation actions.

Import and clients() never write or launch programs. Call install() only from a
user-selected Install action; see docs/CLIENT_SUPPORT.md for the UI contract.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid

try:
    from . import paths
except ImportError:
    import paths

_LABELS = {
    "claude-desktop": "Claude Desktop",
    "claude-code": "Claude Code",
    "codex-desktop": "OpenAI · Codex Desktop",
    "codex-cli": "OpenAI · Codex CLI",
    "gemini-cli": "Gemini CLI",
}
_MANUAL = {
    "codex-desktop": "https://developers.openai.com/codex/app/windows/",
}
_LOCK = threading.RLock()
INSTALL_TIMEOUT = 300
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _name():
    # Compatibility until the distribution's separately owned metadata is renamed.
    return "BimOn-Law" if paths.APP_NAME == "BimOn-Code" else paths.APP_NAME


def command() -> tuple[str, list[str]]:
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).parent / "BimOn-Law-MCP.exe"), ["mcp"]
    return sys.executable, [str(Path(__file__).resolve().parents[1] / "main.py"), "mcp"]


def _home():
    return Path(os.environ.get("BIMON_INTEGRATION_HOME") or Path.home()).absolute()


def _location(env, fallback):
    # Isolation takes precedence over *every* real-user override.
    if os.environ.get("BIMON_INTEGRATION_HOME"):
        return _home() / fallback
    return Path(os.environ.get(env) or (_home() / fallback)).absolute()


def _config(client_id):
    if client_id not in _LABELS:
        raise ValueError(f"Unsupported client: {client_id}")
    if client_id == "claude-desktop":
        return _location("APPDATA", "AppData/Roaming") / "Claude/claude_desktop_config.json"
    if client_id == "claude-code":
        if os.environ.get("CLAUDE_CONFIG_DIR") and not os.environ.get("BIMON_INTEGRATION_HOME"):
            return Path(os.environ["CLAUDE_CONFIG_DIR"]).absolute() / ".claude.json"
        return _home() / ".claude.json"
    if client_id.startswith("codex-"):
        return _location("CODEX_HOME", ".codex") / "config.toml"
    return _location("GEMINI_CLI_HOME", ".") / ".gemini/settings.json"


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _read(path):
    raw = path.read_bytes() if path.exists() else None
    if path.suffix == ".toml":
        import tomlkit
        doc = tomlkit.parse(raw.decode("utf-8-sig")) if raw is not None else tomlkit.document()
        key = "mcp_servers"
    else:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs,
                         parse_constant=lambda s: (_ for _ in ()).throw(ValueError(s))) if raw is not None else {}
        key = "mcpServers"
    if not isinstance(doc, Mapping) or (key in doc and not isinstance(doc[key], Mapping)):
        raise ValueError("Configuration root and MCP servers must be objects/tables")
    return raw, doc, key


def _owned(entry):
    exe, args = command()
    if not isinstance(entry, Mapping) or entry.get("type", "stdio") != "stdio":
        return False
    if any(k in entry for k in ("url", "httpUrl")):
        return False
    actual = entry.get("command")
    if not isinstance(actual, str) or not os.path.isabs(actual):
        return False
    return os.path.normcase(os.path.normpath(actual)) == os.path.normcase(os.path.normpath(exe)) and entry.get("args") == args


def _write(path, raw, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Refuse symlink targets; do not redirect config writes through a link.
    if path.is_symlink():
        raise ValueError("Refusing symlink configuration")
    if (path.read_bytes() if path.exists() else None) != raw:
        raise ValueError("Configuration changed; retry after closing the client")
    backup = None
    if raw is not None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        backup = path.with_name(f"{path.name}.{stamp}.{uuid.uuid4().hex[:8]}.bak")
        with backup.open("xb") as stream:
            stream.write(raw)
        shutil.copymode(path, backup)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if raw is not None:
            shutil.copymode(path, temp)
        if (path.read_bytes() if path.exists() else None) != raw:
            raise ValueError("Configuration changed; retry after closing the client")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return backup


def register(client_id: str, remove: bool = False) -> str:
    """Merge only our entry; return a human-readable success/no-op/error message."""
    try:
        with _LOCK:
            path = _config(client_id)
            raw, doc, key = _read(path)
            servers = doc.get(key, {})
            name = _name()
            owned = [n for n in dict.fromkeys((name, "BimOn-Code")) if _owned(servers.get(n))]
            if remove:
                if not owned:
                    return "No owned registration to remove."
                for n in owned:
                    del servers[n]
            else:
                if name in servers and not _owned(servers[name]):
                    return f"Error: {name} belongs to another invocation; left unchanged."
                if name in servers and "BimOn-Code" not in owned:
                    return "Already registered."
                if key not in doc:
                    doc[key] = {}
                servers = doc[key]
                if name not in servers:
                    exe, args = command()
                    # Preserve entry options when migrating an owned legacy entry.
                    servers[name] = servers["BimOn-Code"] if "BimOn-Code" in owned else {"command": exe, "args": args}
                if "BimOn-Code" in owned and name != "BimOn-Code":
                    del servers["BimOn-Code"]
            if path.suffix == ".toml":
                import tomlkit
                text = tomlkit.dumps(doc)
            else:
                text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
            backup = _write(path, raw, text)
            return f"{'Unregistered' if remove else 'Registered'}: {path}" + (f"; backup: {backup}" if backup else "")
    except Exception as exc:
        return f"Error: configuration not updated: {exc}"


def _which(name):
    isolated = bool(os.environ.get("BIMON_INTEGRATION_HOME"))
    if isolated:
        # No host PATH probing in sandboxed discovery.
        for suffix in (".exe", ".cmd", ""):
            candidate = _home() / "bin" / (name + suffix)
            if candidate.is_file():
                return str(candidate)
    else:
        found = shutil.which(name)
        if found:
            return found
        if os.name != "nt":
            return None
    # Recheck on every call: a running GUI retains the pre-install PATH.
    # The allowlist prevents arbitrary path traversal through this fallback.
    if name not in ("node", "npm", "npx", "claude", "codex", "gemini"):
        return None
    program_files = (_home() / "ProgramFiles" if isolated else
                     Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles")
                          or (os.environ.get("SystemDrive", "C:") + "/Program Files")))
    directories = []
    if name in ("node", "npm", "npx"):
        directories.append(program_files / "nodejs")
    directories.append(_location("APPDATA", "AppData/Roaming") / "npm")
    for directory in directories:
        for suffix in ((".exe",) if name == "node" else (".exe", ".cmd")):
            candidate = directory / (name + suffix)
            if candidate.is_file():
                return str(candidate)
    return None


def _detected(client_id):
    cli = {"claude-code": "claude", "codex-cli": "codex", "gemini-cli": "gemini"}.get(client_id)
    if cli:
        found = _which(cli)
        if not found and client_id == "claude-code":
            candidate = _home() / ".local/bin/claude.exe"
            found = str(candidate) if candidate.is_file() else None
        return found
    local = _location("LOCALAPPDATA", "AppData/Local")
    if client_id == "claude-desktop":
        candidates = [local / "AnthropicClaude/claude.exe", local / "Programs/Claude/Claude.exe"]
        packages = ("Claude_*", "Anthropic.Claude_*")
    else:
        candidates = [local / "Programs/Codex/Codex.exe"]
        packages = ("OpenAI.Codex_*", "OpenAI.ChatGPT-Desktop_*")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    # Store package data is evidence, not proof of a working installation.
    for pattern in packages:
        for candidate in (local / "Packages").glob(pattern):
            if candidate.is_dir():
                return f"Store package data: {candidate} (may be stale)"
    return None


def _npm_prefix(npm, node):
    """Bypass Windows batch shims without invoking a command shell.

    Standard Node installations and npm's global shim both place npm-cli.js
    under node_modules/npm/bin beside the launcher. Fail closed for unusual
    layouts rather than attempting to execute npm.cmd via CreateProcess.
    """
    if Path(npm).suffix.lower() == ".exe":
        return [npm]
    if os.name != "nt" and Path(npm).suffix.lower() not in (".cmd", ".bat", ".ps1"):
        return [npm]
    for launcher in (npm, node):
        script = Path(launcher).parent / "node_modules/npm/bin/npm-cli.js"
        if script.is_file():
            return [node, str(script)]
    return None


def _plan(client_id):
    if client_id in _MANUAL:
        return None, f"Manual official desktop installation: {_MANUAL[client_id]}"
    if client_id in ("claude-code", "claude-desktop"):
        winget = _which("winget")
        if not winget:
            return None, "Requires WinGet (Microsoft App Installer); install it explicitly first."
        package = "Anthropic.Claude" if client_id == "claude-desktop" else "Anthropic.ClaudeCode"
        return [winget, "install", "--id", package, "--exact", "--source", "winget", "--silent", "--disable-interactivity"], f"WinGet: {package}; Windows runtime prerequisites apply."
    npm, node = _which("npm"), _which("node")
    if not npm or not node:
        return None, "Requires Node.js LTS and npm; use the explicit Install Node.js LTS prerequisite action first."
    package = "@openai/codex" if client_id == "codex-cli" else "@google/gemini-cli"
    prefix = _npm_prefix(npm, node)
    if prefix is None:
        return None, "Cannot locate npm-cli.js beside npm or Node.js; repair the Node.js LTS/npm installation explicitly."
    return prefix + ["install", "--global", package], f"npm install --global {package}; requires supported Node.js (Gemini: >=20)."


def clients() -> list[dict]:
    """Read-only discovery. Detection is independent of registration."""
    result = []
    for client_id, label in _LABELS.items():
        path = _config(client_id)
        detected = _detected(client_id)
        argv, plan = _plan(client_id)
        detail = f"{path}; {detected or 'Application not detected'}; {plan}"
        registered = False
        try:
            _, doc, key = _read(path)
            registered = _owned(doc.get(key, {}).get(_name()))
            if _owned(doc.get(key, {}).get("BimOn-Code")):
                detail += "; owned legacy registration can be migrated"
        except Exception as exc:
            detail += f"; config error: {exc}"
        result.append(dict(id=client_id, label=label, detected=bool(detected),
                           registered=registered, detail=detail, installable=bool(argv)))
    return result


def install(client_id: str) -> str:
    """Blocking explicit UI action, bounded to 300s; never registers MCP."""
    if client_id not in _LABELS:
        return f"Error: unsupported client: {client_id}"
    # Tests/development using the isolated home cannot accidentally install globally.
    if os.environ.get("BIMON_INTEGRATION_HOME"):
        return "Error: installation blocked while BIMON_INTEGRATION_HOME is set."
    try:
        argv, plan = _plan(client_id)
        if not argv:
            return plan if client_id in _MANUAL else f"Error: {plan}"
        run_options = {}
        if client_id in ("codex-cli", "gemini-cli"):
            node = _which("node")
            version = subprocess.run([node, "--version"], capture_output=True,
                                     text=True, errors="replace", timeout=10, shell=False,
                                     creationflags=_NO_WINDOW)
            minimum = 20 if client_id == "gemini-cli" else 16
            if version.returncode or int(version.stdout.strip().lstrip("v").split(".")[0]) < minimum:
                return f"Error: requires Node.js >= {minimum}; install Node.js LTS explicitly."
            # npm lifecycle scripts also need Node despite the GUI's stale PATH.
            env = os.environ.copy()
            env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
            run_options["env"] = env
        result = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                                timeout=INSTALL_TIMEOUT, shell=False, creationflags=_NO_WINDOW,
                                **run_options)
        output = (result.stderr or result.stdout or "").strip()[-2000:]
        if result.returncode:
            return f"Error: installation failed ({result.returncode}): {output}"
        return "Installation completed. Restart the client/terminal, sign in, then explicitly register MCP."
    except subprocess.TimeoutExpired:
        return "Error: installation timed out; check package-manager status before retrying."
    except (OSError, ValueError) as exc:
        return f"Error: installation failed: {exc}"


def install_prerequisites() -> str:
    """Install Node.js LTS only after an explicit prerequisite checkbox/button.

    Never called by discovery, register(), or install(). The UI/main dispatcher
    may map its special node-lts action here; it is not an MCP client ID.
    """
    if os.environ.get("BIMON_INTEGRATION_HOME"):
        return "Error: prerequisite installation blocked while BIMON_INTEGRATION_HOME is set."
    try:
        winget = _which("winget")
        if not winget:
            return "Error: Requires WinGet (Microsoft App Installer); install it explicitly first."
        argv = [winget, "install", "--id", "OpenJS.NodeJS.LTS", "--exact",
                "--source", "winget", "--scope", "machine", "--silent",
                "--disable-interactivity", "--accept-package-agreements",
                "--accept-source-agreements"]
        result = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                                timeout=INSTALL_TIMEOUT, shell=False, creationflags=_NO_WINDOW)
        if result.returncode:
            output = (result.stderr or result.stdout or "").strip()[-2000:]
            return f"Error: prerequisite installation failed ({result.returncode}): {output}"
        return "Node.js LTS prerequisite installation completed. Select the desired client installation next."
    except subprocess.TimeoutExpired:
        return "Error: prerequisite installation timed out; check WinGet status before retrying."
    except (OSError, ValueError) as exc:
        return f"Error: prerequisite installation failed: {exc}"
