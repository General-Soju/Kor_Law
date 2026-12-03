# BimOn-Law client support

Official documentation checked 2026-12-03. This module targets native Windows
distribution clients, not WSL or remote/cloud sessions.

| API client ID | User configuration | Installation action |
| --- | --- | --- |
| `claude-desktop` | `%APPDATA%/Claude/claude_desktop_config.json`, `mcpServers` | `winget install --id Anthropic.Claude --exact --source winget --silent --disable-interactivity` |
| `claude-code` | `~/.claude.json`, top-level `mcpServers` (user scope) | `winget install --id Anthropic.ClaudeCode --exact --source winget --silent --disable-interactivity` |
| `codex-desktop` | `$CODEX_HOME/config.toml`, otherwise `~/.codex/config.toml`, `mcp_servers` | Manual official [Windows desktop installation](https://developers.openai.com/codex/app/windows/) |
| `codex-cli` | Same file as native Codex desktop | `npm install --global @openai/codex` |
| `gemini-cli` | `~/.gemini/settings.json`, `mcpServers` | `npm install --global @google/gemini-cli` |

Claude Desktop's local stdio configuration is documented by the
[official MCP guide](https://modelcontextprotocol.io/docs/develop/connect-local-servers).
Claude Code has separate [MCP scopes](https://code.claude.com/docs/en/mcp) and
[native WinGet installation](https://code.claude.com/docs/en/setup). It is not
interchangeable with Claude Desktop chat configuration.

Claude Desktop installation was verified against Microsoft's
[winget-pkgs installer manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/a/Anthropic/Claude/1.1617.0/Anthropic.Claude.installer.yaml):
package ID `Anthropic.Claude`, publisher Anthropic PBC, x64/arm64 installers
hosted at `downloads.claude.ai`, and SHA-256 hashes. This is Microsoft's package
catalog, not an Anthropic-owned repository. The action uses the exact ID and
`winget` source; WinGet selects the current applicable release and verifies its
hash. No hash bypass or arbitrary installer URL is used. Codex desktop remains
manual because this integration has no verified automatic desktop plan.

Codex supports [stdio MCP in TOML](https://developers.openai.com/codex/mcp/).
Its native Windows app and CLI [share Codex home](https://learn.chatgpt.com/docs/windows/windows-app);
WSL uses a separate Linux home unless deliberately configured otherwise. The two
Codex rows intentionally show the same registration state, but separate detection
and installation plans. CLI installation does not install the desktop application.
See the [official CLI instructions](https://developers.openai.com/codex/cli/).

Gemini support means [Gemini CLI MCP](https://geminicli.com/docs/tools/mcp-server/),
with [user settings](https://geminicli.com/docs/reference/configuration/) and
[official npm installation](https://geminicli.com/docs/get-started/installation/).
There is no Gemini desktop stdio target in this implementation. Gemini web/mobile
and third-party desktop wrappers are not claimed as supported clients.
Do not add a `gemini-desktop` row: the UI should explain that Gemini CLI is the
supported local stdio client and Gemini desktop is not supported here.

## API and UI responsibilities

`clients()` returns dictionaries with exactly `id`, `label`, `detected`,
`registered`, `detail`, and `installable`. It is read-only and never starts a
process. `detail` includes the effective path, detection evidence, install plan
or missing prerequisites, and parse errors. `installable` means an automatic
plan with its package manager present, not an assurance of installation success.
Desktop manual-download rows return false. Detection uses PATH/local executables
and known desktop install/package-data locations. Store data can be stale;
portable/custom installs can be missed. A config file alone does not establish
installation, and CLI discovery does not establish desktop installation.

`register(client_id, remove=False)` returns a human-readable result, including
`Error:` on refusal. `remove=True` removes owned registrations only.
The caller must check the returned `Error:` prefix before reporting success or
continuing an installation/registration workflow; failures are not exceptions.
`registered` means the canonical entry matches this invocation; it does not
assert that the client connected, enabled the server, or granted tool permission.
Restart the client and inspect its MCP tools/status after registration. Managed
policy and project configuration can override user configuration.

`install(client_id)` is an explicit action boundary: wire it only to an Install
button for the selected client, after showing `detail`. Never call from startup,
discovery, registration, or a default selection. This three-file change does not
wire or modify the existing UI/launcher. Run the blocking call on a UI worker:
Node version probing is limited to 10 seconds and installation to 300 seconds.
Subprocesses use argument lists with `shell=False` and Windows `CREATE_NO_WINDOW`
(zero on other platforms), including the Node version probe. To avoid WinError
193 from a native `npm.cmd` launch, the integration runs `node.exe` with
`node_modules/npm/bin/npm-cli.js` found beside npm or Node. This matches the
[official npm shim layout](https://github.com/npm/cli/blob/latest/bin/npm.cmd).
No command shell is involved; paths with spaces or shell metacharacters remain
literal arguments. Missing scripts fail with repair instructions instead of
attempting to run a batch file. Nonstandard npm prefix overrides are not resolved.
WinGet uses `--silent`; vendor child processes may still show their own UI.

All installation failures, missing prerequisites, blocked isolation, version
errors, and timeouts return strings beginning `Error:` so the caller must stop
the installation workflow on that prefix. Successful installation returns
`Installation completed...`; a manual Codex desktop plan returns its official
URL with explanatory text and does not imply installation succeeded.
On timeout inspect package-manager status before retrying;
an installer may have launched a child process. Client installation never invokes
prerequisite installation, automatic registration, or automatic browser launch.
Manual desktop actions return the official URL for the UI to display.

### Explicit Node.js LTS prerequisite action

`install_prerequisites() -> str` is a separate opt-in action. Invoke it only from
an explicitly selected prerequisite checkbox/button. The main dispatcher's
special `node-lts` action should call this function directly; `node-lts` is not
a client row and is not accepted by `install()` or `register()`. Discovery and
client registration/installation never call it implicitly. If a combined setup
flow is selected, stop on any `Error:` before installing the chosen client and
again before reporting registration success.

The action executes:

```text
winget install --id OpenJS.NodeJS.LTS --exact --source winget --scope machine --silent --disable-interactivity --accept-package-agreements --accept-source-agreements
```

Verified against Microsoft's [OpenJS.NodeJS.LTS manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/o/OpenJS/NodeJS/LTS/24.17.0/OpenJS.NodeJS.LTS.installer.yaml):
the machine-scoped x64/arm64 MSI installers come from `nodejs.org` and include
SHA-256 hashes. WinGet selects the current applicable LTS version. The explicit
UI action authorizes package/source agreements; explain this in the checkbox or
button flow. The machine installer may request UAC elevation; the module does
not bypass or automate approval. The WinGet process uses `CREATE_NO_WINDOW`,
`shell=False`, and a 300-second timeout. Isolation blocks the action before any
lookup/process. Missing WinGet, nonzero exits, launch errors, and timeout all
return `Error:`; success installs no AI client and makes no MCP config edits.

Discovery checks PATH first, then `%ProgramW6432%/nodejs` (or
`%ProgramFiles%/nodejs`) for `node.exe`/`npm.cmd`, and `%APPDATA%/npm` for npm,
Claude, Codex, and Gemini CLI launchers. These paths are checked afresh, so the
running GUI can discover a standard Node installation without a PATH restart.
The npm subprocess also receives a private PATH with Node's directory prepended
for lifecycle scripts; the application's and user's PATH are not modified.
Existing PATH installations retain precedence. Custom install locations still
require an appropriate PATH/configuration.

WinGet must already be available via Microsoft's
[App Installer](https://learn.microsoft.com/en-us/windows/package-manager/winget/).
For npm clients install Node.js LTS and npm explicitly first. The action checks
Node >=16 for Codex (per its [official package metadata](https://github.com/openai/codex/blob/main/codex-cli/package.json))
and >=20 for Gemini, in addition to npm availability. The
vendor's current OS/runtime requirements still apply. Network access, package
permissions, and subsequent account sign-in are separate requirements.

## Ownership and preservation

`command()` returns `(sys.executable, [absolute_repo_main_py, 'mcp'])` in development.
Frozen builds return the sibling `BimOn-Law-MCP.exe` with `['mcp']`, never the GUI
executable. The packaged distribution must include that executable.

The canonical key derives from `paths.APP_NAME`. For older metadata that still
contains `BimOn-Code`, the module maps that legacy value to `BimOn-Law` without
modifying the separately owned metadata file. Ownership requires the full absolute
command and exact argument list, with no remote URL or non-stdio transport.
Different installations/interpreters are deliberately not considered owned.
An actual `BimOn-Code.exe` invocation is intentionally preserved even when its
executable is in the same directory; directory proximity does not establish
ownership of the new `BimOn-Law-MCP.exe` invocation.
An owned `BimOn-Code` entry migrates with its options retained; an unrelated legacy
entry is retained. A foreign canonical entry blocks registration. Unregister
removes only owned canonical/legacy entries and preserves unrelated servers.

Malformed/ambiguous JSON (including duplicate keys), malformed TOML, and invalid
root/server-container types are never overwritten. JSON is reformatted while
unrelated values are retained; JSON comments are rejected rather than stripped.
TOML is edited with `tomlkit` to retain unrelated comments and settings. No-op
actions do not write. Each replacement of an existing file gets a timestamped,
uniquely named byte-for-byte `.bak` beside it. Writes use a flushed temporary file
in the same directory and atomic replacement, preserving file mode. Symlink
config files are refused. An in-process lock and byte comparisons detect common
concurrent edits, but this is not a cross-process locking protocol: close clients
before editing their configuration. Backups can contain user secrets; they are
kept beside the source under the same directory's permissions.

`BIMON_INTEGRATION_HOME` redirects all paths beneath the supplied directory,
including synthetic `AppData/Roaming` and `AppData/Local`, and supersedes real
`APPDATA`, `LOCALAPPDATA`, `CODEX_HOME`, `CLAUDE_CONFIG_DIR`, and `GEMINI_CLI_HOME`.
Discovery then looks only at synthetic paths and `<home>/bin`, never host PATH.
Node's fallback is `<home>/ProgramFiles/nodejs`; global npm launchers use
`<home>/AppData/Roaming/npm`. Real ProgramFiles/ProgramW6432 values are ignored.
Installation is blocked while isolation is set. Outside isolation, Codex honors
`CODEX_HOME`, Claude Code honors `CLAUDE_CONFIG_DIR` for `.claude.json`, and Gemini
honors `GEMINI_CLI_HOME` as the replacement home containing `.gemini`.

## Dependency and validation

Runtime dependency: `tomlkit>=0.13,<1` (tested with 0.15.3). Add it to the eventual
dependency/build manifest; no existing manifest was changed in this task.
The import is lazy so missing tomlkit produces a Codex config error while JSON
clients remain usable. Test dependency: `pytest`.

Run `python -m pytest tests/test_integrations.py -q`. Tests isolate all configuration
paths, prohibit real subprocess execution/PATH lookup by default, and mock every
installer call. No live client configuration or installed client is changed.
