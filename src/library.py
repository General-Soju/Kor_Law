"""Native GUI library service (no web server).

documents() searches category/law/title/body, returns absolute paths sorted by those
fields. text() accepts an absolute path or a data-root-relative path. Imports
and collect return one ``SUCCESS|SKIPPED|ERROR: source: detail`` per input;
folder imports return one per supported regular file, excluding links/data.
catalog raises on transport, API, schema and pagination errors (never partial
results). collect's optional callback receives each completed status string;
callback exceptions propagate after that item has committed. Reuse collect for
selected updates. Items require name/target and optionally id/category/org/date;
missing IDs are resolved by an exact, unique catalog name match.

Limits: 32 MiB input/response, 16 MiB extracted text, 2000 PDF pages, 100 search
pages. PDF extraction requires pypdf; image-only PDFs require external OCR.
Writes are serialized in this process. Directory promotion uses same-volume
renames with backup/rollback, not a crash-atomic transaction across directory
and JSON files. Other writer processes must be coordinated by the caller.
Generic documents use <law>_본문.md and require a separate MCP text reader;
the existing article reader does not understand them.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import paths

MAX_BYTES = 32 * 1024 * 1024
MAX_TEXT_BYTES = 16 * 1024 * 1024
MAX_PDF_PAGES = 2000
MAX_CATALOG_PAGES = 100
TIMEOUT = 30
SUPPORTED = {'.md', '.txt', '.pdf', '.xml'}
MANIFEST = 'library_manifest.json'
TARGETS = {'law': '국가법령', 'ordin': '자치법규', 'admrul': '행정규칙'}
FIELDS = {
    'law': ('law', '법령명한글', '법령ID'),
    'ordin': ('law', '자치법규명', '자치법규ID'),
    'admrul': ('admrul', '행정규칙명', '행정규칙일련번호'),
}
_LOCK = threading.RLock()


def _safe(value):
    value = unicodedata.normalize('NFKC', str(value))
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', value)
    value = re.sub(r'\s+', '_', value).strip(' .')[:70].rstrip(' .')
    if not value or value in {'.', '..'}:
        value = '_unnamed'
    if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', value, re.I):
        value = '_' + value
    return value


def _root():
    return Path(paths.get_data_dir()).resolve()


def _inside(path, root):
    return path == root or root in path.parents


def _no_links(path):
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
            raise ValueError('symbolic links/junctions are not allowed')
        if part.exists() and getattr(part.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('reparse points are not allowed')


def _bounded(path, limit=None):
    if limit is None:
        limit = MAX_BYTES
    with path.open('rb') as stream:
        value = stream.read(limit + 1)
    if len(value) > limit:
        raise ValueError(f'size exceeds {limit} bytes')
    return value


def _decode(data):
    for encoding in ('utf-8-sig', 'cp949'):
        try:
            return data.decode(encoding).replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeDecodeError:
            pass
    raise ValueError('text must be UTF-8 or CP949')


def _checked_text(value):
    if not value.strip() or '\x00' in value:
        raise ValueError('empty or binary text (PDF may require OCR)')
    if len(value.encode('utf-8')) > MAX_TEXT_BYTES:
        raise ValueError('extracted text exceeds size limit')
    return value


def documents(query='', include_text=False):
    """Case-insensitive substring search of category/law/title/body.

    List only category/law/md/*.md; originals and staging never indexed.
    Unreadable/oversized bodies cannot match body searches. Empty query lists all.
    """
    root = _root()
    result = []
    needle = str(query).casefold()
    for path in root.glob('*/*/md/*.md'):
        try:
            _no_links(path)
            if not path.is_file() or not _inside(path.resolve(), root):
                continue
            category, law, _, title = path.relative_to(root).parts
            title = Path(title).stem
            content = None
            if include_text or needle not in f'{category} {law} {title}'.casefold():
                content = _decode(_bounded(path, MAX_TEXT_BYTES))
            if needle not in f'{category} {law} {title}'.casefold():
                if needle not in (content or '').casefold():
                    continue
            row = dict(path=str(path.resolve()), category=category, law=law, title=title)
            if include_text:
                row['content'] = content or ''
            result.append(row)
        except (OSError, ValueError):
            continue
    return sorted(result, key=lambda row: tuple((row[k].casefold(), row[k])
                                               for k in ('category', 'law', 'title', 'path')))


def text(path):
    root = _root()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root / candidate
    _no_links(candidate)
    candidate = candidate.resolve(strict=True)
    if not _inside(candidate, root) or not candidate.is_file():
        raise ValueError('path must be a file inside the data root')
    return _decode(_bounded(candidate, MAX_TEXT_BYTES))


def _xml(data):
    # Also catches UTF-16/32 declarations before ElementTree expands entities.
    probe = data.replace(b'\x00', b'').upper()
    if b'<!DOCTYPE' in probe or b'<!ENTITY' in probe:
        raise ValueError('DTD/entities are not allowed')
    root = ET.fromstring(data)
    for element in root.iter():
        tag = element.tag.lower()
        if tag in {'error', 'errormsg', 'errormessage', 'errmsg', '오류'}:
            raise ValueError('law.go.kr returned an error response')
        if tag in {'resultcode', 'errorcode'} and (element.text or '').strip() not in {'', '0', '00', '0000', 'INFO-000'}:
            raise ValueError('law.go.kr returned an error code')
    return root


def _detail(root, target=None):
    for kind, metadata, name_tag in (
        ('ordin', '자치법규기본정보', '자치법규명'),
        ('admrul', '행정규칙기본정보', '행정규칙명'),
        ('law', '기본정보', '법령명_한글'),
    ):
        info = root.find('.//' + metadata)
        if info is None and root.tag == metadata:
            info = root
        if info is not None:
            name = (info.findtext(name_tag) or info.findtext('법령명한글') or '').strip()
            if name and (target is None or target == kind):
                return kind, name
    raise ValueError('not a matching law.go.kr detail document')


def _parse(root, stage, name, target):
    import ingest_pipeline as parsers
    md = stage / 'md'
    md.mkdir()
    # Existing parser interpolates 조문번호 into fallback filenames.
    for element in root.findall('.//조문번호'):
        element.text = _safe(element.text or '')
    parser = (parsers.parse_and_save_admrul_articles if target == 'admrul'
              else parsers.parse_and_save_articles)
    count = parser(root, str(md), name, _safe(name))
    if not count or not any(p.is_file() and p.stat().st_size for p in md.glob('*.md')):
        raise ValueError('detail parser produced no article/body text')
    parsers.parse_and_save_addenda(root, str(md), _safe(name))
    parsers.parse_and_save_attachments(root, str(md), _safe(name))
    total = 0
    for file in md.iterdir():
        _no_links(file)
        total += file.stat().st_size
        if total > MAX_TEXT_BYTES:
            raise ValueError('parsed text exceeds size limit')
        _checked_text(_decode(_bounded(file, MAX_TEXT_BYTES)))


def _manifest(law):
    file = law / MANIFEST
    _no_links(file)
    if not file.exists():
        return {}
    value = json.loads(_bounded(file).decode('utf-8'))
    if not isinstance(value, dict):
        raise ValueError('invalid library manifest')
    return value


def _destination(category, name, identity=None):
    parent = _root() / _safe(category)
    _no_links(parent)
    parent.mkdir(parents=True, exist_ok=True)
    dest = parent / _safe(name)
    _no_links(dest)
    if identity and dest.exists():
        manifest = _manifest(dest)
        existing = manifest.get('identity')
        # Legacy collected folders have no manifest. Adopt only exact safe names.
        if existing != identity and (manifest or dest.name != name.replace(' ', '_')):
            dest = parent / (_safe(name) + '--' + hashlib.sha256(identity.encode()).hexdigest()[:12])
            _no_links(dest)
            if dest.exists() and _manifest(dest).get('identity') != identity:
                raise ValueError('destination identity collision')
    return dest


def _promote(stage, destination, after=None):
    """Rollback the law directory if target tracking fails; retain failed backup."""
    backup = stage.parent / 'backup'
    had_old = destination.exists()
    if had_old:
        os.replace(destination, backup)
    try:
        os.replace(stage, destination)
        if after:
            after()
    except Exception:
        if destination.exists():
            os.replace(destination, stage)
        if had_old:
            os.replace(backup, destination)
        raise


def _provenance(source, data):
    return dict(source=str(source), time=datetime.now(timezone.utc).isoformat(),
                sha256=hashlib.sha256(data).hexdigest(), size=len(data))


@contextmanager
def _temporary():
    root = _root()
    # Outside the indexed tree, on the same volume for directory renames.
    temporary = Path(tempfile.mkdtemp(prefix='.bimon-library-', dir=root.parent))
    try:
        yield temporary
    except Exception as exc:
        if (temporary / 'backup').exists():
            # If rollback itself fails, never delete the only surviving old law.
            raise RuntimeError(f'{exc}; recovery backup retained at {temporary / "backup"}') from exc
        shutil.rmtree(temporary)
        raise
    else:
        # A locked obsolete backup must not turn a committed import into ERROR.
        shutil.rmtree(temporary, ignore_errors=True)


def _import_one(filename, category):
    source = Path(filename).expanduser().absolute()
    _no_links(source)
    source = source.resolve(strict=True)
    if _inside(source, _root()):
        return 'SKIPPED: ' + str(filename) + ': already inside data root'
    if not source.is_file() or source.suffix.lower() not in SUPPORTED:
        raise ValueError('unsupported file (MD/TXT/PDF/XML only)')
    data = _bounded(source)
    provenance = _provenance(source, data)
    for manifest_path in _root().glob('*/*/' + MANIFEST):
        _no_links(manifest_path)
        if any(entry.get('sha256') == provenance['sha256']
               for entry in _manifest(manifest_path.parent).get('originals', [])):
            return f'SKIPPED: {filename}: duplicate SHA-256'
    name = source.stem
    root = None
    if source.suffix.lower() == '.xml':
        root = _xml(data)
        target, name = _detail(root)
    dest = _destination(category, name)
    if dest.exists():
        suffix = hashlib.sha256((str(source) + provenance['sha256']).encode()).hexdigest()[:12]
        dest = dest.with_name(dest.name + '--' + suffix)
        _no_links(dest)
        if dest.exists():
            raise ValueError('destination collision; no files overwritten')
    with _temporary() as temporary:
        stage = Path(temporary) / 'law'
        stage.mkdir()
        originals = stage / 'originals'
        originals.mkdir()
        original = originals / (_safe(source.stem) + source.suffix.lower())
        original.write_bytes(data)
        shutil.copystat(source, original)
        provenance['file'] = str(original.relative_to(stage))
        if root is not None:
            _parse(root, stage, name, target)
        else:
            if source.suffix.lower() == '.pdf':
                from pypdf import PdfReader
                reader = PdfReader(BytesIO(data))
                if reader.is_encrypted:
                    raise ValueError('encrypted PDF is not supported')
                if len(reader.pages) > MAX_PDF_PAGES:
                    raise ValueError('PDF page limit exceeded')
                chunks, size = [], 0
                for page in reader.pages:
                    chunk = page.extract_text() or ''
                    size += len(chunk.encode('utf-8'))
                    if size > MAX_TEXT_BYTES:
                        raise ValueError('PDF text exceeds size limit')
                    chunks.append(chunk)
                body = '\n\n'.join(chunks)
            else:
                body = _decode(data)
            body = _checked_text(body)
            (stage / 'md').mkdir()
            (stage / 'md' / (_safe(name) + '_본문.md')).write_text(body, encoding='utf-8', newline='\n')
        paths.write_json(stage / MANIFEST, dict(version=1, name=name, kind='import', originals=[provenance]))
        _promote(stage, dest)
    return f'SUCCESS: {filename}: {dest}'


def import_files(filenames: list[str], category='직접 가져오기') -> list[str]:
    results = []
    with _LOCK:
        paths.initialize()
        for filename in filenames:
            try:
                result = _import_one(filename, category)
            except Exception as exc:
                result = f'ERROR: {filename}: {exc}'
            results.append(result)
    return results


def import_folder(folder, category='직접 가져오기') -> list[str]:
    """Sorted recursive snapshot; links and the entire own data subtree excluded."""
    try:
        base = Path(folder).expanduser().absolute()
        _no_links(base)
        base = base.resolve(strict=True)
        if not base.is_dir():
            raise ValueError('not a folder')
        if _inside(base, _root()):
            return [f'SKIPPED: {folder}: already inside data root']
        files = []
        def allowed(path):
            try:
                _no_links(path)
                return not _inside(path.resolve(), _root())
            except ValueError:
                return False
        def scan_error(error):
            raise error
        for directory, dirs, names in os.walk(base, followlinks=False, onerror=scan_error):
            dirs[:] = sorted(d for d in dirs if allowed(Path(directory) / d))
            for name in sorted(names):
                path = Path(directory) / name
                if path.suffix.lower() in SUPPORTED and allowed(path) and path.is_file():
                    files.append(str(path))
        return import_files(sorted(files, key=str.casefold), category)
    except Exception as exc:
        return [f'ERROR: {folder}: {exc}']


def _fetch(endpoint, **params):
    key = paths.get_oc_key()
    if not key:
        raise ValueError('law.go.kr OC key is not configured')
    query = urllib.parse.urlencode(dict(OC=key, type='XML', **params))
    request = urllib.request.Request('https://www.law.go.kr/DRF/' + endpoint + '?' + query)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(MAX_BYTES + 1)
    except Exception as exc:
        # HTTP/transport exception messages may embed the complete request URL.
        # Suppress the exception chain too, so GUI traceback dialogs stay safe.
        message = str(exc)
        for secret in sorted({key, urllib.parse.quote(key, safe=''), urllib.parse.quote_plus(key)},
                             key=len, reverse=True):
            message = message.replace(secret, '[REDACTED]')
        message = re.sub(r'(?i)([?&]OC=)[^&\s\'"<>]*', r'\1[REDACTED]', message)
        error_type = TimeoutError if isinstance(exc, TimeoutError) else RuntimeError
        raise error_type('law.go.kr request failed: ' + message) from None
    if len(data) > MAX_BYTES:
        raise ValueError('API response exceeds size limit')
    return data


def catalog(query, target) -> list[dict]:
    """Return all results, 100 rows/page, at most MAX_CATALOG_PAGES (100).

    There is no 300-result truncation. Limit/incomplete-page/API failures raise
    rather than returning a partial list. Each request has a 30-second timeout;
    there are no automatic retries. GUI callers should run this on a worker.
    """
    if target not in FIELDS:
        raise ValueError('target must be law, ordin or admrul')
    container, name_tag, id_tag = FIELDS[target]
    result, seen = [], set()
    for page in range(1, MAX_CATALOG_PAGES + 1):
        root = _xml(_fetch('lawSearch.do', target=target, query=query, display=100, page=page))
        if root.tag.lower() not in {'lawsearch', 'ordinsearch', 'admrulsearch'}:
            raise ValueError('unexpected catalog response')
        count = root.findtext('totalCnt')
        if count is None or not count.strip().isdigit():
            raise ValueError('catalog missing valid totalCnt')
        total = int(count)
        rows = root.findall(container)
        added = 0
        for row in rows:
            name, identifier = (row.findtext(name_tag) or '').strip(), (row.findtext(id_tag) or '').strip()
            if not name or not identifier:
                raise ValueError('catalog row missing name or ID')
            if identifier in seen:
                continue
            seen.add(identifier)
            added += 1
            result.append(dict(name=name, id=identifier, target=target,
                               org=(row.findtext('지자체기관명' if target == 'ordin' else '소관부처명') or '').strip(),
                               date=(row.findtext('시행일자') or '').strip()))
        if len(result) == total:
            return result
        if not added or len(result) > total:
            raise ValueError('incomplete or inconsistent catalog pagination')
    raise ValueError('catalog page limit exceeded; narrow the query')


def _track(category, item):
    file = Path(paths.TARGET_JSON_PATH)
    value = json.loads(file.read_text(encoding='utf-8-sig')) if file.exists() else {}
    if not isinstance(value, dict) or any(not isinstance(rows, list) for rows in value.values()):
        raise ValueError('invalid target_laws.json')
    rows = value.setdefault(category, [])
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError('invalid target law entry')
    rows[:] = [row for row in rows if not (row.get('target') == item['target'] and
               (str(row.get('id', '')) == item['id'] or
                (not row.get('id') and row.get('name') == item['name'])))]
    rows.append({key: item[key] for key in ('name', 'id', 'target')})
    paths.write_json(file, value)


def _collect_one(item):
    name, target = str(item['name']).strip(), item['target']
    if not name or target not in TARGETS:
        raise ValueError('valid name and target are required')
    identifier = str(item.get('id') or '').strip()
    if not identifier:
        matches = [row for row in catalog(name, target) if row['name'] == name]
        if len(matches) != 1:
            raise ValueError('name must resolve to exactly one catalog ID')
        identifier = matches[0]['id']
    category = _safe(item.get('category') or TARGETS[target])
    identity = target + ':' + identifier
    data = _fetch('lawService.do', target=target, ID=identifier)
    root = _xml(data)
    _, actual_name = _detail(root, target)
    if unicodedata.normalize('NFKC', actual_name) != unicodedata.normalize('NFKC', name):
        raise ValueError('detail name does not match requested law')
    # IDs may be omitted in detail responses, but must agree when supplied.
    id_tags = {'law': '법령ID', 'ordin': '자치법규ID', 'admrul': '행정규칙일련번호'}
    actual_id = root.findtext('.//' + id_tags[target])
    if actual_id and actual_id.strip() != identifier:
        raise ValueError('detail ID does not match requested law')
    if item.get('existing_folder'):
        # UI updates retain legacy folder spellings (middle dots, omitted suffixes).
        # Re-verify identity from local evidence, not from the supplied path alone.
        import law_inventory
        dest = Path(item['existing_folder']).absolute()
        _no_links(dest)
        dest = dest.resolve(strict=True)
        if dest.parent.parent != _root() or dest.parent.name != category:
            raise ValueError('existing law folder must match the data category')
        existing = next((row for row in law_inventory.inventory()
                         if Path(row['folder']).resolve() == dest), None)
        if (not existing or existing.get('source') == '파일' or
                (existing.get('target'), existing.get('id')) != (target, identifier)):
            raise ValueError('existing law folder identity does not match requested law')
    else:
        dest = _destination(category, name, identity)
    with _temporary() as temporary:
        stage = Path(temporary) / 'law'
        if dest.exists():
            for directory, dirs, files in os.walk(dest):
                for entry in dirs + files:
                    _no_links(Path(directory) / entry)
            shutil.copytree(dest, stage)
            if (stage / 'md').exists():
                shutil.rmtree(stage / 'md')
        else:
            stage.mkdir()
        _parse(root, stage, name, target)
        manifest = _manifest(stage)
        originals = manifest.setdefault('originals', [])
        record = _provenance('law.go.kr:' + identity, data)
        original = stage / 'originals' / (record['sha256'] + '.xml')
        original.parent.mkdir(exist_ok=True)
        original.write_bytes(data)
        record['file'] = str(original.relative_to(stage))
        if not any(row.get('sha256') == record['sha256'] for row in originals):
            originals.append(record)
        manifest.update(version=1, name=name, kind='collected', identity=identity)
        paths.write_json(stage / MANIFEST, manifest)
        tracked = dict(name=name, target=target, id=identifier)
        _promote(stage, dest, lambda: _track(category, tracked))
    return f'SUCCESS: {name}: {dest}'


def collect(items: list[dict], progress=None) -> list[str]:
    results = []
    with _LOCK:
        paths.initialize()
        for item in items:
            try:
                result = _collect_one(item)
            except Exception as exc:
                label = item.get('name', '?') if isinstance(item, dict) else str(item)
                result = f'ERROR: {label}: {exc}'
            results.append(result)
            if progress is not None:
                progress(result)
    return results
