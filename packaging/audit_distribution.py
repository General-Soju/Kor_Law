"""Inspect unpacked release files AND compressed Python archives without printing secrets."""
import argparse
import json
import os
from pathlib import Path
import re
import zipfile
from PyInstaller.archive.readers import CArchiveReader


def audit(bundle):
    root = Path(__file__).resolve().parents[1]
    secrets = set()
    for path in (root / 'config.json', Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'BimOn-Law/config.json'):
        if path.is_file():
            for key, value in json.loads(path.read_text(encoding='utf-8-sig')).items():
                if any(word in key.lower() for word in ('key', 'token', 'secret', 'password')) and isinstance(value, str) and len(value) >= 4:
                    secrets.add(value)
    if os.environ.get('KOR_LAW_OC'):
        secrets.add(os.environ['KOR_LAW_OC'])
    private = [str(Path.home()), str(root), str(Path.home()).replace('\\', '/')]
    patterns = {
        'github-token': rb'(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})',
        'openai-token': rb'sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{40,}',
        'google-api-key': rb'AIza[A-Za-z0-9_-]{35}',
        'aws-access-id': rb'(?<![A-Za-z0-9+/])AKIA[0-9A-Z]{16}(?![A-Za-z0-9+/])',
        'private-key': rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/=\r\n]{64,}-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    }
    findings = []
    count = 0

    def inspect(label, raw):
        nonlocal count
        count += 1
        if any(value.encode(enc) in raw for value in secrets for enc in ('utf-8', 'utf-16le')):
            findings.append({'file': label, 'kind': 'known-local-credential'})
        if any(value.encode(enc) in raw for value in private for enc in ('utf-8', 'utf-16le')):
            findings.append({'file': label, 'kind': 'private-build-path'})
        for kind, pattern in patterns.items():
            if re.search(pattern, raw):
                findings.append({'file': label, 'kind': kind})

    forbidden = {'config.json', 'target_laws.json', '.env', '.claude.json', 'auth.json', 'credentials.json'}
    for path in bundle.rglob('*'):
        if not path.is_file():
            continue
        label = str(path.relative_to(bundle))
        if path.name in forbidden or any(p in {'.git', '.codex', '.claude', 'BimOn-results'} for p in path.relative_to(bundle).parts):
            findings.append({'file': label, 'kind': 'private-file'})
        inspect(label, path.read_bytes())
        if path.suffix == '.zip':
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    inspect(label + '!' + name, archive.read(name))
    for executable in ('BimOn-Law.exe', 'BimOn-Law-MCP.exe'):
        archive = CArchiveReader(str(bundle / executable))
        for name in archive.toc:
            if name.endswith('.pyz'):
                pyz = archive.open_embedded_archive(name)
                for module in pyz.toc:
                    raw = pyz.extract(module, raw=True)
                    if raw:
                        inspect(executable + '!' + module, raw)
            else:
                raw = archive.extract(name)
                if raw:
                    inspect(executable + '!' + name, raw)
    return {'scanned_blobs': count, 'known_credentials_checked': len(secrets), 'findings': findings}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.bundle.resolve())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(1 if result['findings'] else 0)
