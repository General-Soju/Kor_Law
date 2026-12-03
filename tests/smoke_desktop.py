"""Run native UI in isolated storage; exercise every page and save visual evidence."""
import os
from pathlib import Path
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
scratch = root / 'scratch' / 'native-smoke'
scratch.mkdir(parents=True, exist_ok=True)
os.environ['QT_QPA_PLATFORM'] = 'windows' if os.name == 'nt' else 'offscreen'
os.environ['BIMON_LAW_HOME'] = str(scratch / 'profile')
os.environ['BIMON_INTEGRATION_HOME'] = str(scratch / 'clients')
sys.path.insert(0, str(root / 'src'))
from PySide6.QtWidgets import QApplication, QMessageBox
from desktop import Window, STYLE
import library
import paths

app = QApplication([])
app.setStyleSheet(STYLE)
window = Window()
window.show()


def wait_job():
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
        if not window.job:
            app.processEvents()
            if not window.job:
                break
    assert not window.job, 'UI worker did not finish'
    app.processEvents()


wait_job()
window.grab().save(str(scratch / '01-library.png'))
with tempfile.TemporaryDirectory() as temp:
    sample = Path(temp) / '검증용법령.txt'
    sample.write_text('제1조 목적\n테스트용 자료이며 실제 법령이 아닙니다. 네이티브콘솔검증', encoding='utf-8')
    window.selected_imports = [str(sample)]
    window.run_import()
    wait_job()
window.search.setText('네이티브콘솔검증')
window.refresh_library()
wait_job()
assert window.docs.topLevelItemCount() >= 1
assert '네이티브콘솔검증' in window.reader.toPlainText()
window.grab().save(str(scratch / '02-document.png'))
window.populate_catalog([{'name': '테스트법령', 'id': '1', 'target': 'law', 'org': '테스트기관', 'date': '20261203'}])
window.check_catalog(True)
from PySide6.QtCore import Qt
assert window.catalog_tree.topLevelItem(0).child(0).checkState(0) == Qt.CheckState.Checked
for i, name in enumerate(['library', 'download', 'import', 'settings']):
    window.pages.setCurrentIndex(i)
    app.processEvents()
    window.grab().save(str(scratch / f'{i + 3:02}-{name}.png'))
window.show_settings()
assert window.pages.count() == 4
assert window.settings_pages.currentIndex() == 0
window.show_advanced_settings()
app.processEvents()
assert window.settings_pages.currentIndex() == 1
assert window.clients.topLevelItemCount() == 5
window.grab().save(str(scratch / '07-settings-advanced.png'))
window.show_settings()
assert window.settings_pages.currentIndex() == 0
window.copy_connection()
assert 'BimOn-Law' in app.clipboard().text()
window.key.setText('test-key-not-real')
window.save_settings()
assert paths.get_oc_key() == 'test-key-not-real'
window.key.setText('')
window.save_settings()
window.close()
print('Native UI: 4 pages + advanced settings, worker/import/full-text/read, group checks, settings and clipboard PASSED')
