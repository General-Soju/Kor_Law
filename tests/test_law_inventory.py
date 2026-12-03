"""Offline read-only inventory and conservative ownership contract tests."""
import json
from pathlib import Path
import sys
import types

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import law_inventory as subject
import library


@pytest.fixture
def data(tmp_path, monkeypatch):
    root = tmp_path / 'data'
    monkeypatch.setattr(library.paths, 'get_data_dir', lambda: str(root))
    def forbidden(*args, **kwargs):
        raise AssertionError('inventory must not write or use network')
    monkeypatch.setattr(library.paths, 'initialize', forbidden)
    monkeypatch.setattr(library.paths, 'write_json', forbidden)
    monkeypatch.setattr(library, '_fetch', forbidden)
    monkeypatch.setattr(library.urllib.request, 'urlopen', forbidden)
    return root


def folder(data, name='건축_법', category='기존_분류', count=2):
    law = data / category / name
    (law / 'md').mkdir(parents=True)
    for index in range(count):
        (law / 'md' / f'{index}.md').write_text('본문', encoding='utf-8')
    return law


def manifest(law, **values):
    (law / library.MANIFEST).write_text(json.dumps(values), encoding='utf-8')


def xml(law, target='law', identifier='000123', name='건축 법', date='20261201',
        sub='xml', filename='detail.xml'):
    tag, name_tag, id_tag = {
        'law': ('기본정보', '법령명_한글', '법령ID'),
        'ordin': ('자치법규기본정보', '자치법규명', '자치법규ID'),
        'admrul': ('행정규칙기본정보', '행정규칙명', '행정규칙일련번호'),
    }[target]
    file = law / sub / filename
    file.parent.mkdir(exist_ok=True)
    file.write_text(f'<Service><{tag}><{name_tag}>{name}</{name_tag}>'
                    f'<{id_tag}>{identifier}</{id_tag}><행정규칙ID>WRONG</행정규칙ID>'
                    f'<시행일자>{date}</시행일자></{tag}></Service>', encoding='utf-8')
    return file


def snapshot(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob('*') if p.is_file()}


def test_missing_root_does_not_initialize(data):
    assert subject.inventory() == []
    assert not data.exists()


@pytest.mark.parametrize('target', ['law', 'ordin', 'admrul'])
@pytest.mark.parametrize('sub', ['originals', 'xml'])
def test_xml_identity_date_raw_category_and_read_only(data, target, sub):
    law = folder(data)
    xml(law, target, sub=sub)
    before = snapshot(data)
    assert subject.inventory() == [dict(name='건축 법', category='기존_분류',
        folder=str(law), count=2, target=target, id='000123', date='20261201', source='기존 자료')]
    assert snapshot(data) == before


def test_manifest_identity_name_and_ambiguous_history_date(data):
    law = folder(data, 'safe--hash')
    manifest(law, name='사람이 읽는 법', kind='collected', identity='law:000123',
             originals=[{'time': '2026-12-02T13:00:00+00:00'}, None])
    xml(law, date='20250101', sub='originals', filename='old.xml')
    xml(law, date='20261201', sub='originals', filename='new.xml')
    xml(law, identifier='other', date='20990101')
    row, = subject.inventory()
    assert (row['name'], row['id'], row['date'], row['source'], row['collected_at']) == (
        '사람이 읽는 법', '000123', '', 'API', '2026-12-02')


@pytest.mark.parametrize('dates, expected', [
    (['20990101', '20250101'], ''),
    (['20250101', '20990101'], ''),
    (['20250101', '20250101'], '20250101'),
    (['20250101', ''], ''),
])
def test_history_order_or_future_date_cannot_establish_active_md(data, dates, expected):
    law = folder(data)
    originals = []
    for index, date in enumerate(dates):
        file = xml(law, date=date, sub='originals', filename=f'{index}.xml')
        originals.append(dict(file=str(file.relative_to(law)), time=f'2026-12-0{index+1}T00:00:00Z'))
    manifest(law, kind='collected', identity='law:000123', originals=originals)
    before = snapshot(data)
    row, = subject.inventory()
    assert row['date'] == expected
    assert (row['target'], row['id']) == ('law', '000123')
    assert snapshot(data) == before


def test_import_xml_update_metadata_but_generic_import_has_none(data):
    law = folder(data, 'XML')
    manifest(law, kind='import', name='조례 원문')
    xml(law, 'ordin', sub='originals')
    generic = folder(data, 'generic')
    manifest(generic, kind='import', name='건축 법')
    rows = subject.inventory()
    by_name = {r['name']: r for r in rows}
    assert by_name['조례 원문']['target'] == 'ordin'
    assert by_name['조례 원문']['source'] == '파일'
    # Metadata supports display/ownership; the UI gates updates on source.
    assert by_name['조례 원문']['id'] == '000123'
    assert subject.owned_match(dict(name='조례 원문', target='ordin', id='000123'), rows) is by_name['조례 원문']
    assert by_name['건축 법']['target'] == by_name['건축 법']['id'] == ''
    assert subject.owned_match(dict(name='건축 법', target='law', id='99'), rows) is None


@pytest.mark.parametrize('payload', [b'<broken', b'<random/>',
    b'<!DOCTYPE x [<!ENTITY a "value">]><x>&a;</x>',
    '<!DOCTYPE x [<!ENTITY a "value">]><x>&a;</x>'.encode('utf-16')])
def test_bad_xml_and_manifest_are_ignored_without_writes(data, payload):
    law = folder(data)
    file = xml(law)
    file.write_bytes(payload)
    (law / library.MANIFEST).write_bytes(b'{broken')
    before = snapshot(data)
    row, = subject.inventory()
    assert row['target'] == row['id'] == row['date'] == ''
    assert row['count'] == 2
    assert snapshot(data) == before


def test_bounded_xml_and_nested_reference_not_metadata(data, monkeypatch):
    law = folder(data)
    file = xml(law)
    monkeypatch.setattr(library, 'MAX_BYTES', 20)
    assert subject.inventory()[0]['target'] == ''
    monkeypatch.setattr(library, 'MAX_BYTES', 32 * 1024 * 1024)
    original = file.read_text(encoding='utf-8')
    file.write_text('<wrapper><reference>' + original + '</reference></wrapper>', encoding='utf-8')
    assert subject.inventory()[0]['target'] == ''


def test_conflicting_ids_and_admrul_nonserial_id_are_not_guessed(data):
    law = folder(data)
    xml(law, identifier='1')
    xml(law, identifier='2', filename='other.xml')
    assert subject.inventory()[0]['target'] == subject.inventory()[0]['id'] == ''
    assert subject.owned_match(dict(name='건축 법', target='law', id='3'), subject.inventory()) is None
    other = folder(data, '행정규칙')
    xml(other, 'admrul', identifier='')
    assert all(not r['target'] for r in subject.inventory())


def test_empty_md_and_only_observed_folders(data):
    law = folder(data, count=0)
    (law / 'md' / 'not-md.txt').write_text('ignored')
    (data / 'category' / 'no-md' / 'originals').mkdir(parents=True)
    row, = subject.inventory()
    assert row['count'] == 0
    assert row['name'] == '건축 법'


def test_owned_match_exact_identity_preferred_and_duplicate_identity_safe():
    first = dict(name='같은 이름', target='ordin', id='1', category='서울', source='기존 자료')
    second = dict(first, id='2', category='경기')
    entry = dict(name='바뀐 이름', target='ordin', id='2')
    assert subject.owned_match(entry, [first, second]) is second
    assert subject.owned_match(entry, [second, second.copy()]) is None
    assert subject.owned_match(dict(name='같은 이름', target='ordin', id='3'), [first, second]) is None


def test_owned_match_only_unambiguous_normalized_exact_legacy_names():
    row = dict(name='건축_법', target='', id='', source='기존 자료', category='내_분류')
    entry = dict(name='  건축   법 ', target='law', id='1')
    assert subject.owned_match(entry, [row]) is row
    for other in [dict(row), dict(row, target='ordin', id='9')]:
        assert subject.owned_match(entry, [row, other]) is None
    for changed in [dict(row, source='파일'), dict(row, source='API'),
                    dict(row, id='2'), dict(row, target='ordin'), dict(row, name='서울 건축 법')]:
        assert subject.owned_match(entry, [changed]) is None
    assert subject.owned_match(dict(entry, target='unknown'), [row]) is None


@pytest.mark.parametrize('where', ['category', 'law', 'md', 'article', 'xml', 'manifest'])
def test_symlinks_not_followed(data, tmp_path, where):
    outside = tmp_path / 'outside'
    law = folder(data)
    external = folder(outside)
    file = xml(external)
    manifest(external, kind='collected', identity='law:secret')
    source, target, directory = {
        'category': (data / 'linked', external.parent, True),
        'law': (law.parent / 'linked', external, True),
        'md': (law / 'md', external / 'md', True),
        'article': (law / 'md' / 'link.md', external / 'md' / '0.md', False),
        'xml': (law / 'xml', file.parent, True),
        'manifest': (law / library.MANIFEST, external / library.MANIFEST, False),
    }[where]
    if where == 'md':
        for child in source.iterdir():
            child.unlink()
        source.rmdir()
    try:
        source.symlink_to(target, target_is_directory=directory)
    except OSError:
        pytest.skip('symlink privilege unavailable')
    rows = subject.inventory()
    if where == 'md':
        assert rows == []
    else:
        assert len(rows) == 1 and rows[0]['count'] == 2
        assert rows[0]['target'] == rows[0]['id'] == ''


def test_reparse_point_rejected_without_symlink_privilege(data, monkeypatch):
    law = folder(data)
    file = xml(law)
    original = Path.lstat
    def reparse(path, *args, **kwargs):
        if path == file:
            return types.SimpleNamespace(st_mode=0o100644, st_file_attributes=0x400)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'lstat', reparse)
    assert subject.inventory()[0]['target'] == ''
