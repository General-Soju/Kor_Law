"""Behavioral checks for hierarchical browsing and selected existing-law updates."""
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
temporary = tempfile.TemporaryDirectory(prefix='bimon-navigation-')
home = Path(temporary.name)
os.environ['BIMON_LAW_HOME'] = str(home / 'profile')
os.environ['BIMON_INTEGRATION_HOME'] = str(home / 'clients')
os.environ.pop('BIMON_LAW_DATA', None)
os.environ.pop('KOR_LAW_OC', None)
os.environ['QT_QPA_PLATFORM'] = 'windows' if os.name == 'nt' else 'offscreen'
import paths
import library
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import Qt
from desktop import Window, STYLE

paths.initialize()
law = Path(paths.get_data_dir()) / '기존_분류' / '검증법'
md = law / 'md'
md.mkdir(parents=True)
for number in (10, 2, 1):
    (md / f'검증법_제{number}조.md').write_text(f'# 검증법 제{number}조 (목적)\n\n**피난** 통로 검사입니다.\n\n- 원문 항목', encoding='utf-8')
(md / '검증법_부칙.md').write_text('# 부칙\n\n별도 내용', encoding='utf-8')
(law / 'xml').mkdir()
(law / 'xml/원본.xml').write_text('<법령><기본정보><법령명_한글>검증법</법령명_한글><법령ID>7</법령ID><시행일자>20260101</시행일자></기본정보></법령>', encoding='utf-8')
other = Path(paths.get_data_dir()) / '직접_자료' / '메모' / 'md'
other.mkdir(parents=True)
(other / '메모_본문.md').write_text('원본 줄1\n원본 줄2', encoding='utf-8')
app = QApplication([])
app.setStyleSheet(STYLE)
errors = []
QMessageBox.warning = lambda *args: errors.append(args[-1])
QMessageBox.information = lambda *args: errors.append(args[-1])
window = Window()
window.show()

def settle():
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.02)
        if not window.job:
            app.processEvents()
            time.sleep(.02)
            app.processEvents()
            if not window.job:
                assert not errors, errors
                return
    raise AssertionError('Background operation did not finish')

settle()
assert window.docs.topLevelItemCount() == 2
parent = window.docs.topLevelItem(0).child(0)
assert [Path(parent.child(i).data(0, Qt.ItemDataRole.UserRole)).stem for i in range(4)] == ['검증법_제1조', '검증법_제2조', '검증법_제10조', '검증법_부칙']
assert not window.log.isVisible()
assert '2개 법령' in window.count.text() and '5개 문서' in window.count.text()
window.step_document(1)
assert window.current_document.endswith('검증법_제2조.md')
window.refresh_library()
settle()
assert window.current_document.endswith('검증법_제2조.md'), 'Selection lost after refresh'
window.search.setText('피난')
window.refresh_library()
settle()
assert len(window.leaves) == 3
assert window.reader.extraSelections()
assert '**' not in window.reader.toPlainText(), 'Markdown not rendered'
window.find_next(False)
assert window.reader.textCursor().selectedText() == '피난'
window.category_filter.setCurrentIndex(window.category_filter.findData('직접_자료'))
assert not window.leaves
window.search.clear()
window.category_filter.setCurrentIndex(0)
window.refresh_library()
settle()
window.docs.setCurrentItem(window.leaves[-1])
assert '원본 줄1\n원본 줄2' in window.reader.toPlainText()
window.catalog_mode = 'owned'
window.populate_owned()
window.check_catalog(True)
selected = window.checked_catalog()
assert len(selected) == 1 and selected[0]['category'] == '기존_분류'
assert window.collect_button.isEnabled()
window.populate_catalog([dict(name='검증법', id='7', target='law', date='20260201', org='테스트기관')])
window.check_catalog(True)
assert window.checked_catalog()[0]['category'] == '기존_분류', 'Update would duplicate the law in a different category'
assert '갱신' in window.catalog_tree.topLevelItem(0).child(0).text(1)
calls = []
def collect(items, progress=None):
    calls.extend(items)
    return ['SUCCESS: mocked update']
library.collect = collect
window.collect_selected()
settle()
assert len(calls) == 1 and calls[0]['id'] == '7'
(md / '검증법_제2조.md').write_text('# 제2조\n\n외부갱신확인', encoding='utf-8')
window.search.setText('외부갱신확인')
window.reload_library()
settle()
assert len(window.leaves) == 1 and '외부갱신확인' in window.reader.toPlainText()
before_text = window.reader.toPlainText()
window.reader_size.setCurrentIndex(window.reader_size.findData(18))
window.reader_spacing.setCurrentIndex(window.reader_spacing.findData(190))
assert window.reader.body_px == 18 and window.reader.line_percent == 190
assert paths.read_config()['reader_font_px'] == 18
assert paths.read_config()['reader_line_percent'] == 190
assert window.reader.toPlainText() == before_text
window.close()
print('Navigation PASS: hierarchy, numeric order, selection retention, highlighting, category filter, plain text, owned-only update, category preservation, auto-refresh')
temporary.cleanup()
