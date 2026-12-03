"""Collect installed dependency license texts for redistribution."""
from pathlib import Path
import importlib.metadata as metadata
import re
import shutil

ROOT = Path(__file__).resolve().parent / 'licenses'
PACKAGES = {'pyside6-essentials', 'shiboken6', 'pypdf', 'tomlkit', 'mcp', 'pyproj',
            'shapely', 'numpy', 'pydantic', 'pydantic-core', 'anyio', 'httpx', 'httpcore',
            'starlette', 'uvicorn', 'certifi', 'cryptography', 'cffi', 'attrs', 'jsonschema',
            'jsonschema-specifications', 'referencing', 'rpds-py', 'python-dotenv', 'h11',
            'idna', 'sniffio', 'typing-extensions', 'pydantic-settings', 'httpx-sse',
            'sse-starlette', 'typing-inspection', 'annotated-types', 'packaging', 'pycparser',
            'pillow', 'pywin32', 'pyjwt', 'python-multipart', 'setuptools', 'click',
            'requests', 'urllib3', 'charset-normalizer', 'colorama'}
for dist in metadata.distributions():
    name = dist.metadata.get('Name', '')
    if re.sub('[-_.]+', '-', name).lower() not in PACKAGES:
        continue
    for file in dist.files or []:
        # A Python package named `licenses` contains code/cache too. Only copy
        # license documents; never redistribute developer bytecode paths.
        if (any(part.lower().startswith(('license', 'copying', 'notice')) for part in file.parts)
                and file.suffix.lower() not in {'.py', '.pyc', '.pyo', '.pyd', '.so', '.dll'}
                and '__pycache__' not in file.parts):
            source = Path(dist.locate_file(file))
            if source.is_file():
                destination = ROOT / name / Path(*file.parts[1:])
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
print('Dependency license collection complete')
