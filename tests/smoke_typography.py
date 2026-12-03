"""Inspect resolved glyph fonts and block geometry, and capture scaled layouts."""
import json
import os
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ['BIMON_LAW_HOME'] = str(ROOT / 'scratch/typography/profile')
os.environ['BIMON_INTEGRATION_HOME'] = str(ROOT / 'scratch/typography/clients')
from PySide6.QtWidgets import QApplication, QTextBrowser
from PySide6.QtGui import QFontInfo, QFont, QTextCursor
from PySide6.QtCore import QUrl
from reader import EvidenceBrowser
from desktop import STYLE

sample = '''# 건축물의 구조기준 등에 관한 규칙 제1조 (목적)
조문번호: 1

## 내용
제1조(목적) 이 규칙은 「건축법」 제48조, 제48조의2, 제48조의3 및 같은 법 시행령 제32조에 따라 건축물의 구조내력(構造耐力)의 기준 및 구조계산의 방법과 그에 사용되는 하중(荷重) 등 구조안전에 필요한 사항을 규정함을 목적으로 한다. <개정 2009.12.31, 2017.1.20>

### 항·호·목 표시 검증 (시험 자료)
① 한글과 한자(法令·構造)의 자간과 줄바꿈을 확인합니다.

1. **피난 통로**의 굵은 강조와 원문을 유지합니다.
   1. 하위 항목을 들여쓰기로 구분합니다.
2. 두 번째 항목입니다.

| 항목 | 검토 내용 |
| --- | --- |
| 표 표시 | 긴 한글 문장은 셀 안에서 줄바꿈되어야 합니다. |
| 수치 | 123.45 m² |
'''
app = QApplication([])
app.setStyleSheet(STYLE)
reader = EvidenceBrowser()
reader.resize(1024, 900)
reference = QTextBrowser()
reference.setMarkdown(sample)
reader.setMarkdown(sample)
assert reader.toPlainText() == reference.toPlainText(), 'Typography changed evidence text'
reader.show()
app.processEvents()
records = []
block = reader.document().begin()
while block.isValid():
    iterator = block.begin()
    if not iterator.atEnd():
        cf = iterator.fragment().charFormat()
        font = cf.font()
        heading = block.blockFormat().headingLevel()
        expected = 23 if heading == 1 else 15 if heading else 13 if block.text().startswith('조문번호:') else 16
        assert QFontInfo(font).pixelSize() == expected, (block.text(), QFontInfo(font).pixelSize(), expected)
        assert font.letterSpacing() == 100 and font.wordSpacing() == 0
        expected_line = 135 if heading == 1 else 145 if heading or block.text().startswith('조문번호:') else 170
        assert abs(block.blockFormat().lineHeight() - expected * expected_line / 100) < .01
        records.append({'heading': heading, 'pixels': QFontInfo(font).pixelSize(),
                        'family': QFontInfo(font).family(), 'line_percent': expected_line})
    block = block.next()
cursor = reader.document().find('피난 통로')
assert cursor.charFormat().fontWeight() >= QFont.Weight.Bold
assert reader.loadResource(2, QUrl('file:///private.png')) is None
dpr = reader.devicePixelRatioF()
dest = ROOT / 'scratch/typography' / f'dpr-{dpr:.2f}'
dest.mkdir(parents=True, exist_ok=True)
for width in (1024, 700, 440):
    reader.resize(width, 900)
    app.processEvents()
    reader.grab().save(str(dest / f'reader-{width}.png'))
    assert reader.horizontalScrollBar().maximum() == 0, ('horizontal clipping', width)
    # Word wrapping must keep every rendered line inside the document's width.
    block = reader.document().begin()
    while block.isValid():
        layout = block.layout()
        for n in range(layout.lineCount()):
            assert layout.lineAt(n).naturalTextWidth() <= width, ('line overflow', width, block.text())
        block = block.next()
reader.set_reading_style(20, 190)
assert reader.toPlainText() == reference.toPlainText()
assert reader.body_px == 20 and reader.line_percent == 190
reader.setPlainText('첫째 줄\n둘째 줄\n\n셋째 줄')
assert reader.toPlainText() == '첫째 줄\n둘째 줄\n\n셋째 줄'
(dest / 'metrics.json').write_text(json.dumps({'dpr': dpr, 'blocks': records}, ensure_ascii=False, indent=2), encoding='utf-8')
reader.close()
print(f'Typography PASS: DPR={dpr}, actual font sizes, natural spacing, line height, emphasis/text preservation, 3 widths')
