"""Deterministic Korean evidence typography; source text is never rewritten."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat, QTextOption
from PySide6.QtWidgets import QTextBrowser


class EvidenceBrowser(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.body_px = 16
        self.line_percent = 170
        self.setObjectName('evidenceReader')
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.document().setDocumentMargin(30)
        option = self.document().defaultTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(option)

    def loadResource(self, kind, url):
        # Untrusted document images must not read local files or make requests.
        return None

    def setMarkdown(self, text, *args):
        super().setMarkdown(text, *args)
        self.apply_typography()

    def setPlainText(self, text):
        super().setPlainText(text)
        self.apply_typography()

    def set_reading_style(self, body_px=16, line_percent=170):
        self.body_px = max(14, min(20, int(body_px)))
        self.line_percent = max(150, min(190, int(line_percent)))
        self.apply_typography()

    def apply_typography(self):
        doc = self.document()
        font = QFont('Malgun Gothic')
        font.setPixelSize(self.body_px)
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100)
        font.setWordSpacing(0)
        doc.setDefaultFont(font)
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        block = doc.begin()
        spans = []
        while block.isValid():
            fmt = block.blockFormat()
            heading = fmt.headingLevel()
            metadata = block.text().strip().startswith('조문번호:')
            fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)
            fmt.setTopMargin(0)
            fmt.setBottomMargin(8 if block.textList() else 12)
            # Qt proportional height multiplies the font's internal leading as
            # well, unlike CSS line-height. Use a font-size-based minimum so
            # 16px × 1.7 yields 27.2px and tall mixed-script glyphs cannot clip.
            fmt.setLineHeight(self.body_px * self.line_percent / 100,
                              QTextBlockFormat.LineHeightTypes.MinimumHeight.value)
            size = self.body_px
            if heading:
                size = round(self.body_px * (23 / 16 if heading == 1 else 15 / 16))
                fmt.setLineHeight(size * (1.35 if heading == 1 else 1.45),
                                  QTextBlockFormat.LineHeightTypes.MinimumHeight.value)
                fmt.setTopMargin(0 if heading == 1 else 8)
                fmt.setBottomMargin(10 if heading == 1 else 8)
            elif metadata:
                size = round(self.body_px * 13 / 16)
                fmt.setLineHeight(size * 1.45, QTextBlockFormat.LineHeightTypes.MinimumHeight.value)
                fmt.setBottomMargin(16)
            QTextCursor(block).setBlockFormat(fmt)
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                char = fragment.charFormat()
                # A present FontSizeAdjustment (even 0) overrides FontPixelSize
                # in Qt's resolved font. Remove it on each copied span, not merge.
                char.clearProperty(QTextFormat.Property.FontSizeAdjustment)
                char.clearProperty(QTextFormat.Property.FontPointSize)
                char.setProperty(QTextFormat.Property.FontPixelSize, size)
                char.setFontFamilies(['Malgun Gothic', 'Noto Sans KR', 'Segoe UI'])
                char.setFontLetterSpacingType(QFont.SpacingType.PercentageSpacing)
                char.setFontLetterSpacing(100)
                char.setFontWordSpacing(0)
                if heading:
                    char.setFontWeight(QFont.Weight.DemiBold)
                    char.setForeground(QColor('#162B4D'))
                elif metadata:
                    char.setForeground(QColor('#64748B'))
                spans.append((fragment.position(), fragment.length(), char))
                iterator += 1
            block = block.next()
        for position, length, char in spans:
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(char)
        cursor.endEditBlock()
        self.update_margins()

    def update_margins(self):
        # Keep the scroll bar at the outer edge while limiting the reading line.
        frame = self.document().rootFrame()
        fmt = frame.frameFormat()
        side = max(30, (self.viewport().width() - 800) / 2)
        fmt.setLeftMargin(side)
        fmt.setRightMargin(side)
        fmt.setTopMargin(28)
        fmt.setBottomMargin(30)
        frame.setFrameFormat(fmt)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_margins()
