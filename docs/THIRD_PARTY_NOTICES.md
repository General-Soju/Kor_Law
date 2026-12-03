# Third-party software

BimOn-Law uses dynamically linked Qt/PySide6 (LGPLv3), Python (PSF),
MCP Python SDK (MIT), pypdf (BSD-3-Clause), tomlkit (MIT), pyproj (MIT),
Shapely (BSD-3-Clause), NumPy (BSD-3-Clause), and their dependencies.
Package license texts are included in the `licenses` directory of the installation.
Qt shared libraries are replaceable in `_internal/PySide6`; no restriction on
reverse engineering for debugging modifications to LGPL-covered libraries is intended.
Qt sources: https://code.qt.io/ and https://download.qt.io/official_releases/QtForPython/
PySide sources: https://code.qt.io/pyside/pyside-setup.git/
Python sources: https://www.python.org/downloads/source/
The application does not bundle the user's legal database or API credentials.
