"""Test a built/installed bundle without changing live AI configurations."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

bundle = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
assert (bundle / 'BimOn-Law.exe').is_file()
assert (bundle / 'BimOn-Law-MCP.exe').is_file()
assert not (bundle / 'config.json').exists()
assert not (bundle / 'data').exists()
assert not (bundle / 'target_laws.json').exists()


async def check(exe, env):
    async with asyncio.timeout(40):
        async with stdio_client(StdioServerParameters(command=str(exe), args=['mcp'], env=env)) as (read, write):
            async with ClientSession(read, write) as client:
                init = await client.initialize()
                assert init.serverInfo.name == 'BimOn-Law'
                tools = await client.list_tools()
                for name, args in [('get_target_laws', {}), ('search_laws', {'query': 'BIMON_NATIVE_PROBE'}),
                                   ('list_local_documents', {'query': 'BIMON_NATIVE_PROBE'}),
                                   ('read_local_document', {'document_id': '시험/설치검증/md/설치검증_본문.md'})]:
                    response = await client.call_tool(name, args)
                    assert not response.isError, (name, response)
                    if name == 'list_local_documents':
                        assert '설치검증_본문.md' in str(response), response
                    elif name != 'get_target_laws':
                        assert 'BIMON_NATIVE_PROBE' in str(response), (name, response)
                escaped = await client.call_tool('read_local_document', {'document_id': '../../outside-secret.txt'})
                assert 'PRIVATE_SENTINEL' not in str(escaped)
                return len(tools.tools)


with tempfile.TemporaryDirectory(prefix='bimon-law-bundle-') as temp:
    home = Path(temp)
    env = dict(os.environ, BIMON_LAW_HOME=str(home / 'profile'), BIMON_INTEGRATION_HOME=str(home / 'clients'))
    env.pop('KOR_LAW_OC', None)
    env.pop('BIMON_LAW_DATA', None)
    doc = home / 'profile/data/시험/설치검증/md/설치검증_본문.md'
    doc.parent.mkdir(parents=True)
    doc.write_text('BIMON_NATIVE_PROBE · 테스트 문서, 실제 법령 아님', encoding='utf-8')
    (home / 'outside-secret.txt').write_text('PRIVATE_SENTINEL', encoding='utf-8')
    cfg = home / 'clients/AppData/Roaming/Claude/claude_desktop_config.json'
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({'custom': 42, 'mcpServers': {'unrelated': {'command': 'keep-me'}}}), encoding='utf-8')
    exe = bundle / 'BimOn-Law-MCP.exe'
    def run(*args):
        result = subprocess.run([str(exe), *args], env=env, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=50,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
        return result.stdout
    ids = 'claude-desktop,claude-code,codex-desktop,codex-cli,gemini-cli'
    run('register-mcp', '--clients', ids)
    rows = json.loads(run('clients'))
    assert all(row['registered'] for row in rows)
    content = json.loads(cfg.read_text(encoding='utf-8'))
    assert content['custom'] == 42 and 'unrelated' in content['mcpServers']
    assert content['mcpServers']['BimOn-Law']['command'] == str(exe)
    count = asyncio.run(check(exe, env))
    ui = subprocess.run([str(bundle / 'BimOn-Law.exe'), 'ui-smoke', '--report', str(out)],
                        env=env, timeout=50)
    assert ui.returncode == 0
    assert len(list(out.glob('page-*.png'))) == 4
    run('unregister-mcp')
    assert all(not row['registered'] for row in json.loads(run('clients')))
    assert json.loads(cfg.read_text(encoding='utf-8')) == {'custom': 42, 'mcpServers': {'unrelated': {'command': 'keep-me'}}}
    assert doc.exists()
    result = {'bundle': str(bundle), 'tools': count, 'mcp_calls': 5, 'ui_pages': 4,
              'registrations': 5, 'unrelated_settings_preserved': True, 'keyless_bundle': True}
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
