# -*- mode: python ; coding: utf-8 -*-
import os
ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))
hidden = ['paths', 'desktop', 'library', 'integrations', 'diagnostics', 'mcp_server', 'zoning', 'setback', 'ingest_pipeline', 'mcp.server.fastmcp', 'mcp.server.stdio', 'mcp.server.lowlevel']
a = Analysis([os.path.join(ROOT, 'main.py')], pathex=[os.path.join(ROOT, 'src'), ROOT],
    datas=[(os.path.join(ROOT, 'icon.ico'), '.'), (os.path.join(ROOT, 'docs', 'CLIENT_SUPPORT.md'), 'docs'),
           (os.path.join(ROOT, 'docs', 'THIRD_PARTY_NOTICES.md'), 'docs'), (os.path.join(ROOT, 'packaging', 'licenses'), 'licenses')],
    binaries=[], hiddenimports=hidden, hookspath=[], runtime_hooks=[],
    excludes=['PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtPdf', 'tkinter', 'flask', 'pytest', 'IPython'], noarchive=False)
# QtGui's optional plugins pull in PDF/QML/virtual keyboard components unused by
# this Widgets application. Keep only the image/native-window stack we use.
optional_qt = ('qt6pdf', 'qt6qml', 'qt6quick', 'qt6virtualkeyboard',
               'platforminputcontexts/', 'imageformats/qpdf')
a.binaries = [entry for entry in a.binaries
              if not any(part in entry[0].replace('\\', '/').lower() for part in optional_qt)]
pyz = PYZ(a.pure)
options = dict(exclude_binaries=True, debug=False, strip=False, upx=False,
    icon=os.path.join(ROOT, 'icon.ico'), version=os.path.join(ROOT, 'packaging', 'version.txt'))
gui = EXE(pyz, a.scripts, [], name='BimOn-Law', console=False, **options)
mcp = EXE(pyz, a.scripts, [], name='BimOn-Law-MCP', console=True, **options)
coll = COLLECT(gui, mcp, a.binaries, a.datas, strip=False, upx=False, name='BimOn-Law')
