"""Offline service contract tests. Run: python -m pytest tests/test_library.py."""
import io
import json
from pathlib import Path
import sys
import types
import traceback
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library
import paths


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    home = tmp_path / 'user'
    data = home / 'data'
    monkeypatch.setattr(paths, 'USER_DIR', str(home))
    monkeypatch.setattr(paths, 'TARGET_JSON_PATH', str(home / 'target_laws.json'))
    monkeypatch.setattr(paths, 'get_data_dir', lambda: str(data))
    monkeypatch.setattr(paths, 'get_oc_key', lambda: 'mock-key')
    def forbidden(*args, **kwargs):
        raise AssertionError('live network forbidden')
    monkeypatch.setattr(library.urllib.request, 'urlopen', forbidden)
    # Prevent parser module initialization from reading real user target data.
    paths.initialize()
    import ingest_pipeline
    return data


def source(tmp_path, name='guide.txt', body='본문 테스트'):
    file = tmp_path / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(body, encoding='utf-8')
    return file


def detail(name='테스트법', body='제1조 (목적) 본문', target='law', identifier='1'):
    if target == 'law':
        return (f'<법령><기본정보><법령명_한글>{name}</법령명_한글>'
                f'<법령ID>{identifier}</법령ID></기본정보><조문><조문단위>'
                f'<조문번호>1</조문번호><조문내용>{body}</조문내용></조문단위></조문>'
                '<부칙><부칙내용>부칙 본문</부칙내용></부칙>'
                '<별표><별표단위><별표제목>별표 1</별표제목><별표내용>표</별표내용>'
                '</별표단위></별표></법령>').encode()
    if target == 'ordin':
        return (f'<LawService><자치법규기본정보><자치법규명>{name}</자치법규명>'
                f'<자치법규ID>{identifier}</자치법규ID></자치법규기본정보>'
                f'<조문><조><조문번호>1</조문번호><조내용>{body}</조내용></조></조문></LawService>').encode()
    return (f'<AdmRulService><행정규칙기본정보><행정규칙명>{name}</행정규칙명>'
            f'<행정규칙일련번호>{identifier}</행정규칙일련번호></행정규칙기본정보>'
            f'<조문내용>{body}</조문내용></AdmRulService>').encode()


def network(monkeypatch, payloads):
    requests = []
    iterator = iter(payloads)
    def open_mock(request, timeout):
        assert timeout == library.TIMEOUT
        assert request.full_url.startswith('https://www.law.go.kr/DRF/')
        requests.append(urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query))
        payload = next(iterator)
        if isinstance(payload, Exception):
            raise payload
        return io.BytesIO(payload)
    monkeypatch.setattr(library.urllib.request, 'urlopen', open_mock)
    return requests


def test_import_preserves_original_metadata_and_sorted_listing(tmp_path, isolated):
    a = source(tmp_path, 'z.txt', 'Z 본문')
    b = source(tmp_path, 'a.md', '# A 제목\n본문')
    before = a.stat().st_mtime_ns
    statuses = library.import_files([str(a), str(b)])
    assert all(s.startswith('SUCCESS:') for s in statuses)
    docs = library.documents()
    assert [d['law'] for d in docs] == ['a', 'z']
    assert set(docs[0]) == {'path', 'category', 'law', 'title'}
    assert library.documents('Z') == [docs[1]]
    assert library.text(docs[0]['path']) == b.read_text(encoding='utf-8')
    assert library.text(Path(docs[0]['path']).relative_to(isolated)) == '# A 제목\n본문'
    assert a.stat().st_mtime_ns == before
    manifest_path = isolated / '직접_가져오기' / 'z' / library.MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    record = manifest['originals'][0]
    assert record['source'] == str(a.resolve()) and record['time'].endswith('+00:00')
    assert record['sha256'] == library.hashlib.sha256(a.read_bytes()).hexdigest()
    copied = manifest_path.parent / record['file']
    assert copied.read_bytes() == a.read_bytes()
    assert copied.stat().st_mtime_ns == before
    assert len(library.documents()) == 2  # original MD is not indexed


def test_duplicate_digest_and_same_name_different_sources(tmp_path):
    a = source(tmp_path, 'one/same.txt', 'first')
    b = source(tmp_path, 'two/same.txt', 'second')
    c = source(tmp_path, 'three/other.md', 'first')
    result = library.import_files([str(a), str(b), str(c)])
    assert [s.split(':')[0] for s in result] == ['SUCCESS', 'SUCCESS', 'SKIPPED']
    assert {library.text(d['path']) for d in library.documents()} == {'first', 'second'}
    a.write_text('third', encoding='utf-8')
    assert library.import_files([str(a)])[0].startswith('SUCCESS:')
    assert len(library.documents()) == 3


def test_documents_matches_body_law_title_and_category(tmp_path):
    one = source(tmp_path, '법령명.txt', 'OnlyBodyNeedle 건폐율 60퍼센트')
    two = source(tmp_path, '다른법.md', '# 높이 규정')
    library.import_files([str(one), str(two)], '검색분류')
    assert len(library.documents('검색분류')) == 2
    assert len(library.documents('법령명')) == 1
    assert len(library.documents('_본문')) == 2
    found = library.documents('onlybodyneedle')
    assert len(found) == 1 and found[0]['law'] == '법령명'
    assert library.documents('건폐율 60퍼센트') == found
    assert library.documents('없는내용') == []


def test_full_text_does_not_search_original_files(tmp_path, isolated):
    file = source(tmp_path, 'guide.txt', 'indexed body')
    library.import_files([str(file)])
    original = isolated / '직접_가져오기' / 'guide' / 'originals' / 'guide.txt'
    original.write_text('originalOnlyNeedle', encoding='utf-8')
    assert library.documents('originalOnlyNeedle') == []


@pytest.mark.parametrize('value', ['../..', 'CON', 'NUL.txt', 'COM1', 'LPT²', 'a/b:c*?', ' ', 'a' * 400])
def test_windows_names(value):
    safe = library._safe(value)
    assert len(safe) <= 71 and safe not in {'.', '..', ''}
    assert not any(c in safe for c in '<>:"/\\|?*')
    assert not safe.endswith(('.', ' '))
    assert not library.re.match(r'^(CON|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', safe, library.re.I)


def test_category_traversal_and_external_text_rejected(tmp_path, isolated):
    file = source(tmp_path)
    assert library.import_files([str(file)], '../../CON')[0].startswith('SUCCESS:')
    assert Path(library.documents()[0]['path']).is_relative_to(isolated)
    with pytest.raises(ValueError):
        library.text(file)
    with pytest.raises((ValueError, FileNotFoundError)):
        library.text('../outside.txt')


def test_folder_excludes_data_and_unsupported_files(tmp_path, isolated):
    source(tmp_path, 'in/deep/a.txt', 'hello')
    source(tmp_path, 'in/deep/b.exe', 'unsupported')
    source(tmp_path, 'in/a.MD', '# hi')
    # Walk an ancestor of the data directory, including previously indexed docs.
    existing = source(tmp_path, 'first.txt', 'already indexed')
    library.import_files([str(existing)])
    result = library.import_folder(tmp_path)
    assert len(result) == 3
    assert sum(s.startswith('SUCCESS:') for s in result) == 2
    assert len(library.documents()) == 3
    assert library.import_folder(isolated)[0].startswith('SKIPPED:')
    assert library.import_files([str(Path(library.documents()[0]['path']))])[0].startswith('SKIPPED:')


def test_symlinks_are_not_read_or_imported(tmp_path, isolated):
    external = source(tmp_path, 'outside.txt')
    link = tmp_path / 'link.txt'
    try:
        link.symlink_to(external)
    except OSError:
        pytest.skip('Windows account cannot create symlinks')
    assert library.import_files([str(link)])[0].startswith('ERROR:')
    nested = isolated / 'c' / 'l' / 'md'
    nested.mkdir(parents=True)
    (nested / 'bad.md').symlink_to(external)
    assert library.documents() == []
    with pytest.raises(ValueError):
        library.text(nested / 'bad.md')
    assert len(library.import_folder(tmp_path)) == 1


def test_import_limits_and_batch_isolation(tmp_path, monkeypatch):
    large = source(tmp_path, 'large.txt', 'x' * 100)
    empty = source(tmp_path, 'empty.md', '')
    good = source(tmp_path, 'small.txt', 'ok')
    monkeypatch.setattr(library, 'MAX_BYTES', 10)
    with pytest.raises(ValueError):
        library._bounded(large)
    monkeypatch.setattr(library, 'MAX_TEXT_BYTES', 10)
    result = library.import_files([str(large), str(empty), str(good), str(tmp_path / 'missing')])
    assert [s.split(':')[0] for s in result] == ['ERROR', 'ERROR', 'SUCCESS', 'ERROR']
    assert len(library.documents()) == 1


@pytest.mark.parametrize('target', ['law', 'ordin', 'admrul'])
def test_import_law_xml_uses_existing_parsers(tmp_path, target):
    file = tmp_path / 'law.xml'
    file.write_bytes(detail(target=target))
    assert library.import_files([str(file)])[0].startswith('SUCCESS:')
    assert any('제1조' in d['title'] for d in library.documents())
    if target == 'law':
        assert any('부칙' in d['title'] for d in library.documents())
        assert any('별표' in d['title'] for d in library.documents())


@pytest.mark.parametrize('payload', [b'<error>bad key</error>', b'<html>error</html>',
    b'<anything>arbitrary XML</anything>', b'<LawService/>', b'<broken',
    b'<!DOCTYPE x [<!ENTITY a "bad">]><x>&a;</x>'])
def test_rejects_non_law_xml_without_indexing(tmp_path, payload):
    file = tmp_path / 'bad.xml'
    file.write_bytes(payload)
    assert library.import_files([str(file)])[0].startswith('ERROR:')
    assert library.documents() == [] and file.read_bytes() == payload


def test_parser_failure_is_transactional(tmp_path, monkeypatch):
    import ingest_pipeline
    file = tmp_path / 'law.xml'
    file.write_bytes(detail())
    def fail(root, md, *args):
        (Path(md) / 'partial.md').write_text('partial')
        raise RuntimeError('parser failed')
    monkeypatch.setattr(ingest_pipeline, 'parse_and_save_articles', fail)
    assert library.import_files([str(file)])[0].startswith('ERROR:')
    assert library.documents() == []
    assert not list(Path(paths.get_data_dir()).parent.glob('.bimon-library-*'))


def test_pdf_extraction_and_ocr_failure(tmp_path, monkeypatch):
    file = tmp_path / 'doc.pdf'
    file.write_bytes(b'%PDF mocked')
    page = types.SimpleNamespace(extract_text=lambda: 'PDF text')
    reader = types.SimpleNamespace(is_encrypted=False, pages=[page])
    monkeypatch.setitem(sys.modules, 'pypdf', types.SimpleNamespace(PdfReader=lambda stream: reader))
    assert library.import_files([str(file)])[0].startswith('SUCCESS:')
    assert library.text(library.documents()[0]['path']) == 'PDF text'
    file.write_bytes(b'%PDF image only')
    page.extract_text = lambda: None
    assert 'OCR' in library.import_files([str(file)])[0]
    assert len(library.documents()) == 1


def search_result(rows, total=None, target='law'):
    container, name_tag, id_tag = library.FIELDS[target]
    root = ET.Element({'law': 'LawSearch', 'ordin': 'OrdinSearch', 'admrul': 'AdmRulSearch'}[target])
    ET.SubElement(root, 'totalCnt').text = str(len(rows) if total is None else total)
    for name, identifier in rows:
        row = ET.SubElement(root, container)
        ET.SubElement(row, name_tag).text = name
        ET.SubElement(row, id_tag).text = identifier
        ET.SubElement(row, '지자체기관명' if target == 'ordin' else '소관부처명').text = '기관'
        ET.SubElement(row, '시행일자').text = '20261201'
    return ET.tostring(root, encoding='utf-8')


@pytest.mark.parametrize('target', ['law', 'ordin', 'admrul'])
def test_catalog_pages_ids_encoding_and_schema(monkeypatch, target):
    requests = network(monkeypatch, [search_result([('같은 이름', '1')], 2, target),
                                    search_result([('같은 이름', '2')], 2, target)])
    rows = library.catalog('건축 & 조례', target)
    assert [r['id'] for r in rows] == ['1', '2']
    assert set(rows[0]) == {'name', 'id', 'target', 'org', 'date'}
    assert requests[0]['query'] == ['건축 & 조례']
    assert requests[0]['OC'] == ['mock-key'] and requests[1]['page'] == ['2']
    assert rows[0]['org'] == '기관' and rows[0]['date'] == '20261201'


@pytest.mark.parametrize('payload', [TimeoutError('timeout'), b'<error>key</error>', b'<html/>',
                                    b'<LawSearch/>', b'<broken', search_result([], 1)])
def test_catalog_errors_propagate(monkeypatch, payload):
    network(monkeypatch, [payload])
    with pytest.raises(Exception):
        library.catalog('x', 'law')


def test_catalog_empty_missing_key_and_partial_failure(monkeypatch):
    network(monkeypatch, [search_result([])])
    assert library.catalog('', 'law') == []
    network(monkeypatch, [search_result([('A', '1')], 2), TimeoutError('page two')])
    with pytest.raises(TimeoutError):
        library.catalog('', 'law')
    monkeypatch.setattr(paths, 'get_oc_key', lambda: '')
    with pytest.raises(ValueError, match='OC'):
        library.catalog('', 'law')
    with pytest.raises(ValueError, match='target'):
        library.catalog('', 'unknown')


def test_catalog_explicit_page_limit_raises_without_partial_results(monkeypatch):
    monkeypatch.setattr(library, 'MAX_CATALOG_PAGES', 2)
    requests = network(monkeypatch, [search_result([('A', '1')], 3),
                                    search_result([('B', '2')], 3)])
    with pytest.raises(ValueError, match='page limit exceeded'):
        library.catalog('', 'law')
    assert len(requests) == 2


@pytest.mark.parametrize('encoded', [False, True])
def test_network_errors_never_expose_oc_in_catalog_status_or_callback(monkeypatch, encoded):
    key = 'private+key &테스트'
    monkeypatch.setattr(paths, 'get_oc_key', lambda: key)
    secret = urllib.parse.quote_plus(key) if encoded else key
    url = 'https://www.law.go.kr/DRF/lawService.do?OC=' + secret + '&target=law'
    failure = urllib.error.HTTPError(url, 403, 'denied ' + url, None, None)
    network(monkeypatch, [failure, failure])
    with pytest.raises(RuntimeError) as caught:
        library.catalog('x', 'law')
    formatted = ''.join(traceback.format_exception(caught.value))
    assert key not in formatted and secret not in formatted
    progress = []
    statuses = library.collect([dict(name='테스트법', id='1', target='law')], progress.append)
    assert statuses == progress and statuses[0].startswith('ERROR:')
    assert key not in statuses[0] and secret not in statuses[0]
    assert 'private' not in statuses[0] and '테스트' not in statuses[0].split(':', 2)[-1]
    assert 'REDACTED' in statuses[0]


def test_collect_success_failure_progress_and_update_history(monkeypatch, isolated):
    first = detail()
    second = detail(body='제1조 변경된 본문')
    network(monkeypatch, [first, b'<error>invalid</error>', second])
    item = dict(name='테스트법', id='1', target='law')
    progress = []
    results = library.collect([item, dict(name='실패법', id='2', target='law')], progress.append)
    assert results == progress
    assert [r.split(':')[0] for r in results] == ['SUCCESS', 'ERROR']
    tracked = json.loads(Path(paths.TARGET_JSON_PATH).read_text(encoding='utf-8'))
    assert tracked == {'국가법령': [item]}
    law = isolated / '국가법령' / '테스트법'
    (law / 'originals' / 'user-note.txt').write_text('keep')
    assert library.collect([item])[0].startswith('SUCCESS:')
    manifest = json.loads((law / library.MANIFEST).read_text(encoding='utf-8'))
    assert len(manifest['originals']) == 2
    assert (law / 'originals' / 'user-note.txt').read_text() == 'keep'
    assert any('변경된 본문' in library.text(d['path']) for d in library.documents())
    assert len(json.loads(Path(paths.TARGET_JSON_PATH).read_text(encoding='utf-8'))['국가법령']) == 1


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob('*') if p.is_file()}


@pytest.mark.parametrize('failure', ['empty', 'wrong-name', 'wrong-id', 'tracking', 'rename'])
def test_update_failure_preserves_old_directory_and_targets(monkeypatch, isolated, failure):
    network(monkeypatch, [detail()])
    item = dict(name='테스트법', id='1', target='law', category='내 분류')
    assert library.collect([item])[0].startswith('SUCCESS:')
    before = snapshot(isolated)
    targets_before = Path(paths.TARGET_JSON_PATH).read_bytes()
    payload = detail(body='제1조 새 내용')
    if failure == 'empty':
        payload = detail(body='')
    elif failure == 'wrong-name':
        payload = detail(name='다른법')
    elif failure == 'wrong-id':
        payload = detail(identifier='9')
    elif failure == 'tracking':
        original = paths.write_json
        def fail(path, value):
            if Path(path) == Path(paths.TARGET_JSON_PATH):
                raise OSError('target write denied')
            original(path, value)
        monkeypatch.setattr(paths, 'write_json', fail)
    elif failure == 'rename':
        original = library.os.replace
        def fail(src, dst):
            if Path(src).name == 'law' and Path(dst).name == '테스트법':
                raise OSError('promotion failed')
            original(src, dst)
        monkeypatch.setattr(library.os, 'replace', fail)
    network(monkeypatch, [payload])
    assert library.collect([item])[0].startswith('ERROR:')
    assert snapshot(isolated) == before
    assert Path(paths.TARGET_JSON_PATH).read_bytes() == targets_before


def test_collect_resolves_missing_id_and_distinguishes_same_names(monkeypatch):
    network(monkeypatch, [search_result([('테스트법', '1')]), detail(), detail(identifier='2')])
    results = library.collect([dict(name='테스트법', target='law'),
                               dict(name='테스트법', target='law', id='2')])
    assert all(r.startswith('SUCCESS:') for r in results)
    assert len({d['law'] for d in library.documents()}) == 2
    assert len(json.loads(Path(paths.TARGET_JSON_PATH).read_text(encoding='utf-8'))['국가법령']) == 2


def test_callback_exception_does_not_rollback_committed_law(monkeypatch):
    network(monkeypatch, [detail()])
    def callback(status):
        raise RuntimeError('UI closed')
    with pytest.raises(RuntimeError, match='UI closed'):
        library.collect([dict(name='테스트법', id='1', target='law')], callback)
    assert library.documents()


def test_rollback_failure_retains_recovery_backup(monkeypatch, isolated):
    network(monkeypatch, [detail(), detail(body='제1조 수정')])
    item = dict(name='테스트법', id='1', target='law')
    assert library.collect([item])[0].startswith('SUCCESS:')
    before = snapshot(isolated / '국가법령' / '테스트법')
    original = library.os.replace
    def fail(src, dst):
        if Path(src).name in {'law', 'backup'} and Path(dst).name == '테스트법':
            raise OSError('directory locked')
        original(src, dst)
    monkeypatch.setattr(library.os, 'replace', fail)
    status = library.collect([item])[0]
    assert status.startswith('ERROR:') and 'recovery backup retained' in status
    backups = list(isolated.parent.glob('.bimon-library-*/backup'))
    assert len(backups) == 1 and snapshot(backups[0]) == before
    assert library.documents() == []  # backup must not appear as indexed documents


def test_windows_reparse_points_are_rejected_without_symlink_privilege(tmp_path, monkeypatch):
    file = source(tmp_path)
    original = Path.lstat
    def reparse(path, *args, **kwargs):
        if path == file:
            return types.SimpleNamespace(st_mode=0o100644, st_file_attributes=0x400)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'lstat', reparse)
    assert library.import_files([str(file)])[0].startswith('ERROR:')
    assert library.import_folder(tmp_path) == []


def test_untrusted_article_number_cannot_escape_stage(tmp_path, isolated):
    file = tmp_path / 'unsafe.xml'
    file.write_bytes(detail(body='본문').replace('<조문번호>1</조문번호>'.encode(),
                                               '<조문번호>../../outside</조문번호>'.encode()))
    assert library.import_files([str(file)])[0].startswith('SUCCESS:')
    assert all(Path(doc['path']).is_relative_to(isolated) for doc in library.documents())
    assert not (tmp_path / 'outside.md').exists()


def test_false_parser_success_and_corrupt_target_tracking_are_rejected(monkeypatch, isolated):
    import ingest_pipeline
    network(monkeypatch, [detail(), detail()])
    item = dict(name='테스트법', id='1', target='law')
    original = ingest_pipeline.parse_and_save_articles
    monkeypatch.setattr(ingest_pipeline, 'parse_and_save_articles', lambda *args: 1)
    assert library.collect([item])[0].startswith('ERROR:')
    assert library.documents() == []
    monkeypatch.setattr(ingest_pipeline, 'parse_and_save_articles', original)
    Path(paths.TARGET_JSON_PATH).write_text('invalid JSON', encoding='utf-8')
    assert library.collect([item])[0].startswith('ERROR:')
    assert library.documents() == []
    assert Path(paths.TARGET_JSON_PATH).read_text(encoding='utf-8') == 'invalid JSON'

@pytest.mark.parametrize('identifier, expected', [('1', 'SUCCESS:'), ('2', 'ERROR:')])
def test_existing_legacy_folder_keeps_spelling_and_rechecks_identity(monkeypatch, isolated, identifier, expected):
    old = isolated / '기존분류' / '옛날_표기'
    (old / 'md').mkdir(parents=True)
    (old / 'xml').mkdir()
    (old / 'md/old.md').write_text('기존 자료', encoding='utf-8')
    (old / 'xml/source.xml').write_bytes(detail(identifier=identifier))
    network(monkeypatch, [detail(body='새 본문')])
    status = library.collect([dict(name='테스트법', target='law', id='1', category='기존분류', existing_folder=str(old))])[0]
    assert status.startswith(expected), status
    assert old.exists()
    assert not (isolated / '기존분류' / '테스트법').exists()
    if expected == 'SUCCESS:':
        assert any('새 본문' in library.text(row['path']) for row in library.documents())
    else:
        assert (old / 'md/old.md').read_text(encoding='utf-8') == '기존 자료'


def test_existing_update_folder_outside_data_is_rejected(monkeypatch, isolated, tmp_path):
    outside = tmp_path / 'external'
    outside.mkdir()
    marker = outside / 'keep.txt'
    marker.write_text('keep', encoding='utf-8')
    network(monkeypatch, [detail()])
    status = library.collect([dict(name='테스트법', target='law', id='1', category='기존분류', existing_folder=str(outside))])[0]
    assert status.startswith('ERROR:')
    assert marker.read_text(encoding='utf-8') == 'keep'
