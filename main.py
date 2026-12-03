"""Native GUI and stdio entry points for BimOn-Law."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
import paths


def main():
    parser = argparse.ArgumentParser(description=paths.APP_TITLE)
    parser.add_argument('mode', nargs='?', default='gui', choices=['gui', 'ui-smoke', 'mcp', 'register-mcp', 'unregister-mcp', 'setup-clients', 'clients', 'diagnose'])
    parser.add_argument('--clients', default='')
    parser.add_argument('--install', default='')
    parser.add_argument('--report', default='')
    args = parser.parse_args()
    paths.initialize()
    if args.mode == 'mcp':
        import mcp_server
        mcp_server.mcp.run()
        return 0
    if args.mode in ('gui', 'ui-smoke'):
        if args.mode == 'ui-smoke' and not (os.environ.get('BIMON_LAW_HOME') and os.environ.get('BIMON_INTEGRATION_HOME') and args.report):
            raise ValueError('UI smoke mode requires isolated homes and --report output directory')
        # Windowed PyInstaller has no stdout; old parser diagnostics go to a private log.
        if sys.stdout is None:
            sys.stdout = open(os.devnull, 'w', encoding='utf-8')
        if sys.stderr is None:
            sys.stderr = open(Path(paths.USER_DIR) / 'runtime.log', 'a', encoding='utf-8')
        from desktop import run
        return run(args.report if args.mode == 'ui-smoke' else None)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    import integrations
    if args.mode == 'clients':
        print(json.dumps(integrations.clients(), ensure_ascii=False, indent=2))
        return 0
    if args.mode == 'diagnose':
        from diagnostics import check_mcp
        print(check_mcp())
        return 0
    messages, errors = [], 0
    install_ids = list(filter(None, args.install.split(',')))
    selected = list(filter(None, args.clients.split(',')))
    if args.mode == 'unregister-mcp' and not selected:
        selected = [c['id'] for c in integrations.clients() if c['registered']]
    elif args.mode == 'register-mcp' and not selected:
        selected = [c['id'] for c in integrations.clients() if c['detected']]
    for cid in install_ids:
        try:
            value = integrations.install_prerequisites() if cid == 'node-lts' else integrations.install(cid)
            if value.startswith(('Error:', 'Installation failed', 'Installation timed out', 'Installation blocked', 'Requires ', 'Manual ')):
                errors += 1
            messages.append(f'{cid}: {value}')
        except Exception as exc:
            errors += 1
            messages.append(f'{cid}: 설치 실패 - {exc}')
    for cid in selected:
        try:
            value = integrations.register(cid, remove=args.mode == 'unregister-mcp')
            if value.startswith('Error:'):
                errors += 1
            messages.append(f'{cid}: {value}')
        except Exception as exc:
            errors += 1
            messages.append(f'{cid}: 등록 작업 실패 - {exc}')
    report = '\n'.join(messages) or '선택된 클라이언트 없음'
    if args.report:
        Path(args.report).write_text(report, encoding='utf-8')
    print(report)
    return 1 if errors else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        if getattr(sys, 'frozen', False) and sys.stderr is None:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), 'BimOn-Law 시작 오류', 0x10)
        else:
            raise
