"""Render the editable brand vector to Windows icon resolutions."""
from pathlib import Path
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtCore import Qt
from PIL import Image
root = Path(__file__).resolve().parent.parent
app = QApplication.instance() or QApplication([])
image = QImage(256, 256, QImage.Format.Format_ARGB32)
image.fill(Qt.GlobalColor.transparent)
painter = QPainter(image)
QSvgRenderer(str(root / 'assets/bimon-law.svg')).render(painter)
painter.end()
image.save(str(root / 'assets/bimon-law.png'))
Image.open(root / 'assets/bimon-law.png').save(root / 'icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print('BimOn-Law icon generated')
