"""Check sidebar text fits its actual styled geometry at minimum window size."""
import os
from pathlib import Path
import sys
import time

root = Path(__file__).resolve().parents[1]
out = root / 'scratch/sidebar'
os.environ['BIMON_LAW_HOME'] = str(out / 'profile')
os.environ['BIMON_INTEGRATION_HOME'] = str(out / 'clients')
sys.path.insert(0, str(root / 'src'))
from PySide6.QtWidgets import QApplication, QWidget, QPushButton, QLabel
from desktop import Window, STYLE

app = QApplication([])
app.setStyleSheet(STYLE)
window = Window()
window.resize(1024, 680)
window.show()
deadline = time.monotonic() + 20
while window.job and time.monotonic() < deadline:
    app.processEvents()
    time.sleep(.01)
assert not window.job
app.processEvents()
sidebar = window.findChild(QWidget, 'sidebar')
buttons = sidebar.findChildren(QPushButton)
assert [b.text() for b in buttons] == ['설정']
for widget in buttons + sidebar.findChildren(QLabel):
    assert widget.width() >= widget.minimumSizeHint().width(), (widget.text(), widget.width(), widget.minimumSizeHint().width())
    assert widget.height() >= widget.minimumSizeHint().height(), widget.text()
buttons[0].click()
app.processEvents()
assert window.pages.currentIndex() == 3
assert window.settings_pages.currentIndex() == 0
out.mkdir(parents=True, exist_ok=True)
window.grab().save(str(out / f'settings-dpr-{window.devicePixelRatioF():.2f}.png'))
print(f'Sidebar PASS DPR={window.devicePixelRatioF()} width={sidebar.width()} button={buttons[0].width()}')
window.close()
