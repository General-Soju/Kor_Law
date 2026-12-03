"""Read-only inventory of actual category/law/md folders; never fetch or initialize.

Update callers must reuse the returned raw category. IDs are opaque strings;
administrative rules use the service's serial number, not 행정규칙ID.
Imported XML retains descriptive target/ID metadata: callers must disable updates
for source='파일'. The date is 원문 시행일, not a verified active Markdown version.
"""

from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET

import library


def _string(value):
    return value.strip() if isinstance(value, str) else ''


def _children(folder, directories=False):
    """Check each component before traversing (including Windows reparse points)."""
    try:
        library._no_links(folder)
        children = sorted(folder.iterdir(), key=lambda p: (p.name.casefold(), p.name))
    except (OSError, ValueError):
        return []
    result = []
    for child in children:
        try:
            library._no_links(child)
            if (child.is_dir() if directories else child.is_file()):
                result.append(child)
        except (OSError, ValueError):
            continue
    return result


def _xml_metadata(file):
    try:
        library._no_links(file)
        root = library._xml(library._bounded(file))
        found = []
        for target, tag, names, id_tag in (
            ('law', '기본정보', ('법령명_한글', '법령명한글'), '법령ID'),
            ('ordin', '자치법규기본정보', ('자치법규명',), '자치법규ID'),
            ('admrul', '행정규칙기본정보', ('행정규칙명',), '행정규칙일련번호'),
        ):
            # Only root/basic information, never nested references to other laws.
            infos = [root] if root.tag == tag else root.findall(tag)
            for info in infos:
                name = next((_string(info.findtext(n)) for n in names
                             if _string(info.findtext(n))), '')
                if name:
                    found.append(dict(name=name, target=target,
                                      id=_string(info.findtext(id_tag)),
                                      date=_string(info.findtext('시행일자'))))
        return found[0] if len(found) == 1 else None
    except (OSError, ValueError, ET.ParseError):
        return None


def _metadata(law):
    result = []
    for directory in ('originals', 'xml'):
        for file in _children(law / directory):
            if file.suffix.lower() == '.xml':
                info = _xml_metadata(file)
                if info:
                    result.append(info)
    return result


def _row(law, category, count):
    manifest_path = law / library.MANIFEST
    try:
        manifest = library._manifest(law)
    except (OSError, ValueError):
        manifest = {}
    source = ('API' if manifest.get('kind') == 'collected' else
              '파일' if manifest or manifest_path.exists() or manifest_path.is_symlink()
              else '기존 자료')
    row = dict(name=_string(manifest.get('name')) or law.name.replace('_', ' '),
               category=category, folder=str(law.absolute()), count=count,
               target='', id='', date='', source=source)
    identity = _string(manifest.get('identity')).split(':')
    if len(identity) == 2 and identity[0] in library.TARGETS and identity[1].strip():
        row.update(target=identity[0], id=identity[1].strip())

    metadata = _metadata(law)
    if row['target']:
        metadata = [m for m in metadata if (m['target'], m['id']) ==
                    (row['target'], row['id'])]
    identities = {(m['target'], m['id']) for m in metadata}
    if metadata and len(identities) == 1:
        info = metadata[0]
        # The manifest retains distinct originals, but does not record which
        # one generated the active MD. Re-collecting an older hash does not
        # move its history entry. Neither max effective date nor last entry
        # therefore establishes the active version. Display only consensus.
        dates = {m['date'] for m in metadata}
        names = {m['name'] for m in metadata}
        row.update(target=info['target'] if info['id'] else '',
                   id=info['id'], date=next(iter(dates)) if len(dates) == 1 else '')
        if len(names) == 1 and not _string(manifest.get('name')):
            row['name'] = next(iter(names))
    elif metadata:
        # Conflicting originals cannot establish an update identity.
        names = {m['name'] for m in metadata}
        if len(names) == 1 and not _string(manifest.get('name')):
            row['name'] = next(iter(names))

    originals = manifest.get('originals')
    if isinstance(originals, list):
        times = [_string(item.get('time')) for item in originals if isinstance(item, dict)]
        dates = [t[:10] for t in times if re.match(r'^\d{4}-\d{2}-\d{2}(?:T|$)', t)]
        if dates:
            row['collected_at'] = max(dates)
    return row


def inventory() -> list[dict]:
    """One row per real md directory, including empty directories (count=0).

    Malformed/unreadable metadata is ignored. Generic imports have no inferred
    update target. No config, tracking file, or document is written or created.
    """
    root = Path(library.paths.get_data_dir())
    rows = []
    for category in _children(root, directories=True):
        for law in _children(category, directories=True):
            md = law / 'md'
            try:
                library._no_links(md)
                if not md.is_dir():
                    continue
            except (OSError, ValueError):
                continue
            count = sum(p.suffix == '.md' for p in _children(md))
            rows.append(_row(law, category.name, count))
    return rows


def _name(value):
    # Preserve punctuation and jurisdiction words; never fuzzy/substring match.
    return ' '.join(unicodedata.normalize('NFKC', _string(value)).replace('_', ' ').split())


def owned_match(entry, inventory_rows) -> dict | None:
    """Unique exact target+ID first; name fallback only for anonymous legacy rows.

    Conflicting known IDs, targets, or multiple same-title folders block fallback.
    Return the original row so callers retain the existing category and folder.
    """
    target = _string(entry.get('target'))
    identifier = str(entry.get('id') or '').strip()
    if target not in library.TARGETS:
        return None
    rows = list(inventory_rows)
    if identifier:
        exact = [r for r in rows if r.get('target') == target and r.get('id') == identifier]
        if exact:
            return exact[0] if len(exact) == 1 else None
    name = _name(entry.get('name'))
    same_name = [r for r in rows if name and _name(r.get('name')) == name]
    if len(same_name) != 1:
        return None
    row = same_name[0]
    if (row.get('source') == '기존 자료' and not row.get('id')
            and row.get('target', '') in ('', target)):
        # A blank identity may also mean conflicting XML originals, rather than
        # absent metadata. Never adopt that folder by title alone.
        if row.get('folder'):
            for info in _metadata(Path(row['folder'])):
                if info['id'] or info['target'] != target or _name(info['name']) != name:
                    return None
        return row
    return None
