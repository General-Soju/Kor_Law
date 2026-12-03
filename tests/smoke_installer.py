"""Install/run/uninstall a private test copy; never selects external app installs."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import uuid
import winreg

root = Path(__file__).resolve().parents[1]
output = root / 'scratch' / 'installer-smoke'
output.mkdir(parents=True, exist_ok=True)
target = (output / ('install-' + uuid.uuid4().hex[:8])).resolve()
assert output.resolve() in target.parents
registry_key = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{F92FE2E5-7CB7-4C08-A857-68DF223E9291}_is1'
try:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key):
        raise RuntimeError('An existing BimOn-Law installation is registered; do not overwrite it in this test.')
except FileNotFoundError:
    pass
env = dict(os.environ, BIMON_LAW_HOME=str(output / 'user-data'), BIMON_INTEGRATION_HOME=str(output / 'ai-clients'))
profile = Path(env['BIMON_LAW_HOME'])
profile.mkdir(exist_ok=True)
sentinel = profile / 'retain-user-data.txt'
sentinel.write_text('retain after uninstall', encoding='utf-8')
setup = root / 'packaging/Output/BimOn-Law_Setup_2.2.4.exe'
options = dict(env=env, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
installed = subprocess.run([str(setup), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
                            '/DIR=' + str(target), '/GROUP=BimOn-Law Verification',
                            '/LOG=' + str(output / 'install.log')], **options)
assert installed.returncode == 0, installed.returncode
assert (target / 'BimOn-Law.exe').is_file()
assert (target / 'BimOn-Law-MCP.exe').is_file()
with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key) as key:
    assert winreg.QueryValueEx(key, 'DisplayName')[0].startswith('BimOn-Law')
assert not (Path(env['BIMON_INTEGRATION_HOME']) / '.claude.json').exists(), 'Silent install changed AI config'
probe = subprocess.run([sys.executable, str(root / 'tests/smoke_packaged.py'), str(target), str(output / 'screenshots')], **options)
try:
    assert probe.returncode == 0, probe.returncode
finally:
    # Resolve the actual target again immediately before invoking its uninstaller.
    assert target.resolve().parent == output.resolve()
    uninstall = subprocess.run([str(target / 'unins000.exe'), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
                                '/LOG=' + str(output / 'uninstall.log')], **options)
    assert uninstall.returncode == 0
for _ in range(100):
    if not target.exists():
        break
    time.sleep(.1)
assert not target.exists(), 'Install directory remains'
try:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key):
        raise AssertionError('Uninstall entry remains')
except FileNotFoundError:
    pass
assert sentinel.read_text(encoding='utf-8') == 'retain after uninstall'
shortcuts = Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/BimOn-Law Verification'
assert not shortcuts.exists(), 'Start menu shortcuts remain'
result = {'install': 'passed', 'packaged_checks': 'passed', 'uninstall': 'passed',
          'user_data_retained': True, 'registry_removed': True, 'shortcuts_removed': True,
          'external_AI_apps_installed': False}
(output / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result))
