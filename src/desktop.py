"""BimOn-Law native Windows console. No HTTP server or embedded browser."""
from pathlib import Path
import json
import os
import re
import sys

from PySide6.QtCore import Qt, QThread, Signal, QUrl, QLockFile, QTimer
from PySide6.QtGui import QDesktopServices, QIcon, QFont, QColor, QTextCursor, QTextDocument, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QLineEdit, QComboBox, QStackedWidget, QListWidget,
    QTreeWidget, QTreeWidgetItem, QTextBrowser, QPlainTextEdit, QSplitter,
    QFileDialog, QMessageBox, QProgressBar, QCheckBox, QFormLayout,
    QAbstractItemView, QTextEdit, QHeaderView,
)
import paths
import library
import integrations
import law_inventory
from reader import EvidenceBrowser


def natural_key(value):
    return tuple((1, int(part)) if part.isdigit() else (0, part)
                 for part in re.split(r'(\d+)', value))


def article_key(doc):
    title = doc['title'].removeprefix(doc['law'] + '_')
    number = re.match(r'제(\d+)(?:조)?(?:의(\d+))?', title)
    if number:
        return (0, int(number[1]), int(number[2] or 0), natural_key(title))
    return (1 if '부칙' in title else 2, 0, 0, natural_key(title))


def browse_documents(query):
    documents = library.documents(query, include_text=True)
    for doc in documents:
        content = doc.pop('content', '')
        doc['_search_text'] = f"{doc['category']} {doc['law']} {doc['title']} {content}".casefold()
        caption = doc['title'].removeprefix(doc['law'] + '_').replace('_', ' ')
        try:
            first = content.splitlines()[0].lstrip('# ').strip()
            first = first.removeprefix(doc['law'].replace('_', ' ')).strip(' ·:-')
            if first and len(first) < 160:
                caption = first
        except (OSError, ValueError, IndexError):
            pass
        doc['caption'] = caption
    return documents

STYLE = """
QWidget { font-family: 'Malgun Gothic'; font-size: 14px; color: #0F172A; }
QMainWindow, QWidget#page { background: #F8FAFC; }
QWidget#sidebar { background: #162B4D; }
QLabel#brand { color: white; font-size: 25px; font-weight: 700; }
QLabel#tagline { color: #CBD5E1; }
QListWidget#nav { background: #162B4D; border: none; color: #CBD5E1; outline: none; }
QListWidget#nav::item { padding: 14px 16px; margin: 3px 0; border-radius: 6px; }
QListWidget#nav::item:selected { background: #1F3B6D; color: white; border-left: 3px solid #14B8A6; }
QLabel#title { font-size: 24px; font-weight: 700; }
QLabel#subtitle { color: #475569; }
QPushButton { background: white; border: 1px solid #CBD5E1; padding: 8px 14px; border-radius: 6px; }
QPushButton:hover { background: #F0FDFA; border-color: #0D9488; }
QPushButton#primary { background: #0D9488; color: white; border-color: #0D9488; font-weight: 600; }
QPushButton#primary:hover { background: #0F766E; }
QPushButton:disabled { color: #94A3B8; background: #E2E8F0; border-color: #E2E8F0; }
QLineEdit, QComboBox { background: white; border: 1px solid #CBD5E1; padding: 8px; border-radius: 6px; }
QLineEdit:focus { border: 1px solid #0D9488; }
QTreeWidget, QTextBrowser, QPlainTextEdit { background: white; border: 1px solid #E2E8F0; border-radius: 6px; }
QTreeWidget::item { padding: 7px 6px; }
QTextBrowser#evidenceReader { font-family: 'Malgun Gothic'; font-size: 16px; background: #FFFFFF; border: 1px solid #DCE4EC; border-radius: 8px; }
QTreeWidget::item:selected { background: #CCFBF1; color: #0F172A; }
QHeaderView::section { background: #F1F5F9; padding: 9px; border: none; color: #475569; }
QProgressBar { border: none; background: #E2E8F0; border-radius: 4px; min-height: 7px; max-height: 7px; }
QProgressBar::chunk { background: #0D9488; }
QStatusBar { background: #F1F5F9; }
"""


class Job(QThread):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(str)

    def __init__(self, task, parent):
        super().__init__(parent)
        self.task = task

    def run(self):
        try:
            self.result.emit(self.task())
        except Exception as exc:
            message = str(exc)
            key = paths.get_oc_key()
            if key:
                message = message.replace(key, '[숨김]')
            self.error.emit(message)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        paths.initialize()
        self.setWindowTitle(paths.APP_TITLE)
        self.setWindowIcon(QIcon(str(Path(paths.BUNDLE_DIR) / 'icon.ico')))
        self.resize(1200, 800)
        self.setMinimumSize(1024, 680)
        self.job = None
        self.catalog_items = []
        self.selected_imports = []
        self.import_directory = None
        shell = QWidget()
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QWidget(objectName='sidebar')
        sl = QVBoxLayout(side)
        sl.setContentsMargins(18, 28, 18, 20)
        sl.addWidget(QLabel('BimOn-Law', objectName='brand'))
        sl.addWidget(QLabel('법령 지식베이스 · MCP', objectName='tagline'))
        sl.addSpacing(28)
        self.nav = QListWidget(objectName='nav')
        self.nav.addItems(['법령 열람', '수집 관리', '파일 가져오기'])
        sl.addWidget(self.nav)
        settings_button = self.button('설정', self.show_settings)
        settings_button.setToolTip('설정 및 프로그램 정보')
        sl.addWidget(settings_button)
        sl.addWidget(QLabel(f'BIMON AI  /  v{paths.APP_VERSION}', objectName='tagline'))
        side.ensurePolished()
        side.setFixedWidth(max(180, sl.minimumSize().width()))
        self.pages = QStackedWidget()
        self.content = QWidget()
        body = QVBoxLayout(self.content)
        body.setContentsMargins(24, 24, 24, 16)
        body.addWidget(self.pages, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        body.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(90)
        self.log.setPlaceholderText('작업 결과와 오류가 여기에 표시됩니다. API 키는 기록하지 않습니다.')
        body.addWidget(self.log)
        self.log.hide()
        outer.addWidget(side)
        outer.addWidget(self.content, 1)
        self.setCentralWidget(shell)
        self.make_library()
        self.make_download()
        self.make_import()
        self.make_settings()
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.itemClicked.connect(lambda item: self.pages.setCurrentIndex(self.nav.row(item)))
        self.nav.setCurrentRow(0)
        self.statusBar().showMessage('준비됨 · 법령 자료는 이 PC에 저장됩니다')
        self.log_toggle = QPushButton('작업 내역 보기')
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self.log.setVisible)
        self.statusBar().addPermanentWidget(self.log_toggle)
        QShortcut(QKeySequence('Ctrl+F'), self, activated=self.search.setFocus)
        self.refresh_library()

    def page(self, title, subtitle):
        page = QWidget(objectName='page')
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 12)
        layout.setSpacing(16)
        layout.addWidget(QLabel(title, objectName='title'))
        label = QLabel(subtitle, objectName='subtitle')
        label.setWordWrap(True)
        layout.addWidget(label)
        self.pages.addWidget(page)
        return layout

    def button(self, label, action, primary=False):
        b = QPushButton(label)
        if primary:
            b.setObjectName('primary')
        b.clicked.connect(action)
        return b

    def row(self, *widgets):
        layout = QHBoxLayout()
        for widget in widgets:
            layout.addWidget(widget)
        return layout

    def start(self, title, task, done=None):
        if self.job:
            QMessageBox.information(self, '작업 진행 중', '현재 작업이 끝난 뒤 다시 시도하세요.')
            return
        self.statusBar().showMessage(title)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.pages.setEnabled(False)
        self.job = Job(task, self)
        self.job.result.connect(done or self.report)
        self.job.error.connect(self.failed)
        self.job.progress.connect(self.statusBar().showMessage)
        self.job.finished.connect(self.finished)
        self.job.start()

    def finished(self):
        self.job.deleteLater()
        self.job = None
        self.pages.setEnabled(True)
        self.progress.hide()
        if getattr(self, '_reload_after_job', False):
            self._reload_after_job = False
            QTimer.singleShot(0, self.reload_library)

    def failed(self, message):
        self.log_toggle.setChecked(True)
        self.log.appendPlainText('오류 · ' + message)
        self.statusBar().showMessage('작업 실패 · 아래 오류 내역을 확인하세요')
        QMessageBox.warning(self, '작업을 완료하지 못했습니다', message)

    def report(self, result):
        message = '\n'.join(map(str, result)) if isinstance(result, list) else str(result)
        self.log.appendPlainText(message)
        if any(marker in message for marker in ('ERROR:', 'Error:', '실패')):
            self.log_toggle.setChecked(True)
        self.statusBar().showMessage('작업 종료 · 건별 결과를 확인하세요')

    def make_library(self):
        self.inventory = []
        self.shown_documents = []
        self.full_documents = None
        self.snapshot_root = None
        self.current_document = None
        self.leaves = []
        p = self.page('법령 열람', '분류와 법령을 펼쳐 조문을 선택하세요. Ctrl+F로 검색창에 바로 이동할 수 있습니다.')
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('법령명 또는 본문 검색  ·  예: 건축법, 피난, 대지')
        self.search.returnPressed.connect(self.refresh_library)
        self.category_filter = QComboBox()
        self.category_filter.addItem('모든 분류', '')
        self.category_filter.currentIndexChanged.connect(self.rebuild_tree)
        p.addLayout(self.row(self.search, self.category_filter, self.button('검색', self.refresh_library, True), self.button('전체 보기', self.reset_search)))
        self.count = QLabel('자료 목록을 불러오는 중…')
        p.addWidget(self.count)
        split = QSplitter()
        self.docs = QTreeWidget()
        self.docs.setHeaderLabels(['분류 → 법령 → 조문', '문서'])
        self.docs.setColumnWidth(0, 340)
        self.docs.setColumnWidth(1, 55)
        self.docs.header().setStretchLastSection(False)
        self.docs.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.docs.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.docs.setMinimumWidth(220)
        self.docs.currentItemChanged.connect(self.open_document)
        reading = QWidget()
        rl = QVBoxLayout(reading)
        rl.setContentsMargins(8, 0, 0, 0)
        self.breadcrumb = QLabel('조문을 선택하세요')
        self.breadcrumb.setWordWrap(True)
        self.breadcrumb.setStyleSheet('font-weight:600; color:#0D9488;')
        rl.addWidget(self.breadcrumb)
        self.find_text = QLineEdit()
        self.find_text.setPlaceholderText('열린 본문에서 찾기')
        self.find_text.setClearButtonEnabled(True)
        self.find_text.textChanged.connect(self.highlight)
        self.find_text.returnPressed.connect(lambda: self.find_next(False))
        self.matches = QLabel('')
        rl.addLayout(self.row(self.find_text, self.matches, self.button('이전 일치', lambda: self.find_next(True)), self.button('다음 일치', lambda: self.find_next(False))))
        self.reader = EvidenceBrowser()
        self.reader.setOpenExternalLinks(False)
        self.reader.setOpenLinks(False)
        self.reader.setPlaceholderText('법령을 선택하면 조문이 여기에 표시됩니다.\n\n자료가 없다면 수집 관리 또는 파일 가져오기를 이용하세요.')
        rl.addWidget(self.reader, 1)
        preferences = paths.read_config()
        self.reader_size = QComboBox()
        for size in (14, 16, 18, 20):
            self.reader_size.addItem(f'글자 {size}px', size)
        self.reader_size.setCurrentIndex(max(0, self.reader_size.findData(preferences.get('reader_font_px', 16))))
        self.reader_spacing = QComboBox()
        for spacing in (150, 170, 190):
            self.reader_spacing.addItem(f'줄간격 {spacing / 100:.1f}', spacing)
        self.reader_spacing.setCurrentIndex(max(0, self.reader_spacing.findData(preferences.get('reader_line_percent', 170))))
        self.reader.set_reading_style(self.reader_size.currentData(), self.reader_spacing.currentData())
        self.reader_size.currentIndexChanged.connect(self.change_reading_style)
        self.reader_spacing.currentIndexChanged.connect(self.change_reading_style)
        rl.addLayout(self.row(self.button('이전 조문', lambda: self.step_document(-1)), self.button('다음 조문', lambda: self.step_document(1)), self.button('본문 복사', lambda: QApplication.clipboard().setText(self.reader.toPlainText())), self.reader_size, self.reader_spacing))
        split.addWidget(self.docs)
        split.addWidget(reading)
        split.setSizes([280, 740])
        p.addWidget(split, 1)
        p.addLayout(self.row(self.button('분류만 보기', self.docs.collapseAll), self.button('목록 새로고침', self.reload_library), self.button('수집 · 갱신 관리', lambda: self.nav.setCurrentRow(1))))

    def reset_search(self):
        self.search.clear()
        self.category_filter.setCurrentIndex(0)
        self.refresh_library()

    def change_reading_style(self, *_):
        size, spacing = self.reader_size.currentData(), self.reader_spacing.currentData()
        self.reader.set_reading_style(size, spacing)
        self.highlight()
        try:
            paths.save_config(reader_font_px=size, reader_line_percent=spacing)
        except (OSError, ValueError) as exc:
            self.failed(str(exc))

    def refresh_library(self):
        query = self.search.text().strip()
        if self.full_documents is not None and self.snapshot_root == paths.get_data_dir():
            self.shown_documents = [doc for doc in self.full_documents if query.casefold() in doc['_search_text']]
            self.rebuild_tree()
            return
        self.start('보유 자료 불러오는 중…', lambda: (browse_documents(''), law_inventory.inventory()), self.snapshot_loaded)

    def reload_library(self):
        self.full_documents = None
        self.refresh_library()

    def snapshot_loaded(self, result):
        self.full_documents, inventory = result
        self.snapshot_root = paths.get_data_dir()
        query = self.search.text().strip().casefold()
        self.populate_documents(([doc for doc in self.full_documents if query in doc['_search_text']], inventory))

    def populate_documents(self, result):
        self.shown_documents, self.inventory = result
        old_filter = self.category_filter.currentData()
        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        self.category_filter.addItem('모든 분류', '')
        for category in sorted({row['category'] for row in self.inventory}):
            self.category_filter.addItem(category.replace('_', ' '), category)
        index = self.category_filter.findData(old_filter)
        self.category_filter.setCurrentIndex(max(0, index))
        self.category_filter.blockSignals(False)
        self.rebuild_tree()
        self.populate_owned()
        self.statusBar().showMessage('자료 목록 확인 완료')

    def rebuild_tree(self, *_):
        old_path = self.current_document
        self.docs.blockSignals(True)
        self.docs.clear()
        self.leaves = []
        groups, laws = {}, {}
        category_filter = self.category_filter.currentData()
        documents = [d for d in self.shown_documents if not category_filter or d['category'] == category_filter]
        documents.sort(key=lambda d: (d['category'], d['law'], article_key(d)))
        selected = None
        for doc in documents:
            cat, law = doc['category'], doc['law']
            if cat not in groups:
                group = QTreeWidgetItem([cat.replace('_', ' '), ''])
                self.docs.addTopLevelItem(group)
                groups[cat] = group
            if (cat, law) not in laws:
                parent = QTreeWidgetItem(groups[cat], [law.replace('_', ' '), ''])
                laws[(cat, law)] = parent
            leaf = QTreeWidgetItem(laws[(cat, law)], [doc.get('caption', doc['title']), ''])
            leaf.setData(0, Qt.ItemDataRole.UserRole, doc['path'])
            leaf.setData(0, Qt.ItemDataRole.UserRole + 1, doc)
            leaf.setToolTip(0, doc.get('caption', doc['title']))
            self.leaves.append(leaf)
            if doc['path'] == old_path:
                selected = leaf
        for parent in laws.values():
            parent.setText(1, str(parent.childCount()))
        for parent in groups.values():
            parent.setText(1, str(parent.childCount()) + ' 법령')
            parent.setExpanded(True)
        total = sum(row['count'] for row in self.inventory)
        self.count.setText(f'보유 {len(self.inventory):,}개 법령 · {total:,}개 문서    |    현재 {len(laws):,}개 법령 · {len(documents):,}개 문서')
        self.docs.blockSignals(False)
        if self.leaves:
            selected = selected or self.leaves[0]
            selected.parent().setExpanded(True)
            self.docs.setCurrentItem(selected)
            self.docs.scrollToItem(selected)
        else:
            self.current_document = None
            self.reader.clear()
            self.breadcrumb.setText('검색 결과가 없습니다' if self.search.text() else '보유 자료가 없습니다')
            self.matches.clear()

    def open_document(self, current, previous=None):
        if not current:
            return
        path = current.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            current.setExpanded(True)
            return
        try:
            doc = current.data(0, Qt.ItemDataRole.UserRole + 1)
            self.current_document = path
            self.breadcrumb.setText('  ›  '.join([doc['category'].replace('_', ' '), doc['law'].replace('_', ' '), doc.get('caption', doc['title'])]))
            content = library.text(path)
            if re.search(r'^#{1,6}\s', content, re.MULTILINE):
                self.reader.setMarkdown(content)
            else:
                self.reader.setPlainText(content)
            self.find_text.setText(self.search.text().strip())
            self.highlight()
        except Exception as exc:
            self.reader.setPlainText(str(exc))

    def highlight(self, *_):
        query = self.find_text.text().strip()
        selections = []
        cursor = QTextCursor(self.reader.document())
        if query:
            while len(selections) < 1000:
                cursor = self.reader.document().find(query, cursor)
                if cursor.isNull():
                    break
                selection = QTextEdit.ExtraSelection()
                selection.cursor = cursor
                selection.format.setBackground(QColor('#FEF08A'))
                selection.format.setForeground(QColor('#0F172A'))
                selections.append(selection)
        self.reader.setExtraSelections(selections)
        self.matches.setText(f'{len(selections)}개 일치' if query else '')

    def find_next(self, backwards):
        query = self.find_text.text().strip()
        if not query:
            return
        flags = QTextDocument.FindFlag.FindBackward if backwards else QTextDocument.FindFlag(0)
        if not self.reader.find(query, flags):
            cursor = self.reader.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End if backwards else QTextCursor.MoveOperation.Start)
            self.reader.setTextCursor(cursor)
            self.reader.find(query, flags)

    def step_document(self, delta):
        current = self.docs.currentItem()
        if current in self.leaves:
            index = self.leaves.index(current) + delta
            if 0 <= index < len(self.leaves):
                item = self.leaves[index]
                item.parent().setExpanded(True)
                item.parent().parent().setExpanded(True)
                self.docs.setCurrentItem(item)
                self.docs.scrollToItem(item)

    def make_download(self):
        self.catalog_mode = 'owned'
        p = self.page('수집 관리', '보유 법령을 선택해 갱신하거나 새 법령을 검색해 추가하세요. 직접 가져온 일반 파일은 API 갱신 대상에서 제외합니다.')
        self.catalog_key = QLineEdit(paths.get_oc_key())
        self.catalog_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.catalog_key.setPlaceholderText('다운로드용 법제처 OC 키 입력')
        self.key_state = QLabel('OC 키 저장됨' if paths.get_oc_key() else '다운로드 전 OC 키를 입력하세요')
        p.addLayout(self.row(self.catalog_key, self.button('키 저장', self.save_catalog_key), self.key_state))
        self.catalog_query = QLineEdit()
        self.catalog_query.setClearButtonEnabled(True)
        self.catalog_query.setPlaceholderText('새 법령 제목 검색  ·  예: 건축법, 도시계획')
        self.catalog_query.returnPressed.connect(self.search_catalog)
        self.target = QComboBox()
        for label, value in [('국가법령', 'law'), ('자치법규', 'ordin'), ('행정규칙', 'admrul')]:
            self.target.addItem(label, value)
        p.addLayout(self.row(self.catalog_query, self.target, self.button('새 법령 검색', self.search_catalog, True), self.button('보유 법령 보기', self.show_owned)))
        self.collection_heading = QLabel('보유 법령')
        p.addWidget(self.collection_heading)
        self.catalog_tree = QTreeWidget()
        self.catalog_tree.setHeaderLabels(['선택 / 법령명', '보유 상태', '시행일', '분류 / 기관'])
        self.catalog_tree.setColumnWidth(0, 360)
        self.catalog_tree.setColumnWidth(1, 125)
        self.catalog_tree.setColumnWidth(2, 115)
        self.catalog_tree.itemChanged.connect(self.update_selection_count)
        p.addWidget(self.catalog_tree, 1)
        self.selection_count = QLabel('0개 선택')
        self.collect_button = self.button('선택 다운로드 · 갱신', self.collect_selected, True)
        p.addLayout(self.row(self.button('전체 선택', lambda: self.check_catalog(True)), self.button('선택 해제', lambda: self.check_catalog(False)), self.selection_count, self.collect_button))

    def save_catalog_key(self):
        try:
            value = self.catalog_key.text().strip()
            paths.set_oc_key(value)
            self.key.setText(value)
            self.key_state.setText('OC 키 저장됨' if value else 'OC 키 미설정')
            self.statusBar().showMessage('법제처 OC 키를 저장했습니다')
        except Exception as exc:
            self.failed(str(exc))

    def show_owned(self):
        self.catalog_mode = 'owned'
        self.start('보유 법령 확인 중…', law_inventory.inventory, self.owned_loaded)

    def owned_loaded(self, rows):
        self.inventory = rows
        self.populate_owned()

    def populate_owned(self):
        if self.catalog_mode == 'search':
            self.populate_catalog(self.catalog_items)
            return
        self.catalog_tree.blockSignals(True)
        self.catalog_tree.clear()
        groups = {}
        for row in self.inventory:
            category = row['category']
            if category not in groups:
                parent = QTreeWidgetItem([category.replace('_', ' ')])
                parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                parent.setCheckState(0, Qt.CheckState.Unchecked)
                self.catalog_tree.addTopLevelItem(parent)
                groups[category] = parent
            can_update = row.get('target') in ('law', 'ordin', 'admrul') and row.get('source') != '파일'
            child = QTreeWidgetItem(groups[category], [row['name'], f"보유 · {row['count']}개 문서", self.format_date(row.get('date')), category.replace('_', ' ')])
            if can_update:
                child.setCheckState(0, Qt.CheckState.Unchecked)
                payload = {key: row.get(key, '') for key in ('name', 'target', 'id', 'category')}
                payload['existing_folder'] = row['folder']
                child.setData(0, Qt.ItemDataRole.UserRole, payload)
            else:
                child.setToolTip(0, 'API 연결 정보를 확인할 수 없는 자료입니다. 같은 파일을 새로 가져오거나 새 법령 검색을 이용하세요.')
        self.catalog_tree.expandAll()
        self.catalog_tree.blockSignals(False)
        self.collection_heading.setText(f'보유 법령 {len(self.inventory)}개 · 체크한 법령만 갱신합니다. 시행일 미확인은 원문 확인이 필요합니다.')
        self.update_selection_count()

    @staticmethod
    def format_date(value):
        value = str(value or '')
        return f'{value[:4]}-{value[4:6]}-{value[6:8]}' if re.fullmatch(r'\d{8}', value) else (value or '미확인')

    def search_catalog(self):
        query, target = self.catalog_query.text().strip(), self.target.currentData()
        if not query:
            QMessageBox.information(self, '제목 검색', '검색할 법령명을 입력하세요.')
            return
        self.start('법제처에서 제목 검색 중…', lambda: library.catalog(query, target), self.populate_catalog)

    def populate_catalog(self, items):
        self.catalog_mode = 'search'
        self.catalog_items = items
        self.catalog_tree.blockSignals(True)
        self.catalog_tree.clear()
        groups = {}
        for entry in items:
            group = entry.get('org') or '기타'
            if group not in groups:
                parent = QTreeWidgetItem([group])
                parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
                parent.setCheckState(0, Qt.CheckState.Unchecked)
                self.catalog_tree.addTopLevelItem(parent)
                groups[group] = parent
            owned = law_inventory.owned_match(entry, self.inventory)
            payload = dict(entry)
            if owned and owned.get('source') != '파일':
                payload['category'] = owned['category']
                if owned.get('target') == entry.get('target') and owned.get('id') == str(entry.get('id')):
                    payload['existing_folder'] = owned['folder']
            state = ('파일 보유 · API 새 수집' if owned.get('source') == '파일' else '보유 · 갱신 가능') if owned else '미보유 · 새 수집'
            child = QTreeWidgetItem(groups[group], [entry['name'], state, self.format_date(entry.get('date')), entry.get('org', '')])
            child.setCheckState(0, Qt.CheckState.Unchecked)
            child.setData(0, Qt.ItemDataRole.UserRole, payload)
        self.catalog_tree.expandAll()
        self.catalog_tree.blockSignals(False)
        self.collection_heading.setText(f'제목 검색 결과 {len(items)}개 · 필요한 법령만 체크하세요. 보유 자료는 기존 분류에서 갱신됩니다.')
        self.update_selection_count()

    def check_catalog(self, checked):
        for n in range(self.catalog_tree.topLevelItemCount()):
            self.catalog_tree.topLevelItem(n).setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def checked_catalog(self):
        items = []
        for n in range(self.catalog_tree.topLevelItemCount()):
            parent = self.catalog_tree.topLevelItem(n)
            for j in range(parent.childCount()):
                child = parent.child(j)
                entry = child.data(0, Qt.ItemDataRole.UserRole)
                if entry and child.checkState(0) == Qt.CheckState.Checked:
                    items.append(entry)
        return items

    def update_selection_count(self, *_):
        count = len(self.checked_catalog())
        self.selection_count.setText(f'{count}개 선택')
        self.collect_button.setEnabled(bool(count))

    def collect_selected(self):
        items = self.checked_catalog()
        if not items:
            return
        self.start(f'선택한 법령 {len(items)}건 수집 중…', lambda: library.collect(items, progress=self.job.progress.emit), self.data_changed)

    def data_changed(self, result):
        self.report(result)
        self._reload_after_job = True

    def make_import(self):
        p = self.page('파일 가져오기', '직접 내려받은 파일 또는 폴더를 선택하세요. 원본은 보존하고 검색용 사본을 만듭니다.')
        notice = QLabel('MD · TXT · 텍스트 PDF · 법제처 XML\n스캔 PDF의 OCR, HWP/HWPX는 지원하지 않습니다. 텍스트 PDF나 TXT로 변환해 주세요.\n같은 내용의 중복 파일은 건너뛰고, 이름만 같은 다른 자료는 따로 보관합니다.')
        notice.setWordWrap(True)
        p.addWidget(notice)
        p.addLayout(self.row(self.button('파일 선택', self.choose_files), self.button('폴더 선택', self.choose_import_folder)))
        self.import_list = QPlainTextEdit()
        self.import_list.setReadOnly(True)
        self.import_list.setPlaceholderText('선택한 파일이나 폴더가 여기에 표시됩니다.')
        p.addWidget(self.import_list, 1)
        self.import_category = QLineEdit('직접 가져오기')
        p.addLayout(self.row(QLabel('자료 분류'), self.import_category, self.button('가져오기 및 색인 시작', self.run_import, True)))

    def choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, '가져올 자료 선택', '', '지원 자료 (*.md *.txt *.pdf *.xml)')
        if files:
            self.import_directory = None
            self.selected_imports = files
            self.import_list.setPlainText('\n'.join(files))

    def choose_import_folder(self):
        directory = QFileDialog.getExistingDirectory(self, '자료가 들어 있는 폴더 선택')
        if directory:
            self.import_directory = directory
            self.selected_imports = []
            self.import_list.setPlainText('하위 폴더의 지원 자료를 함께 가져옵니다.\n' + directory)

    def run_import(self):
        category = self.import_category.text().strip() or '직접 가져오기'
        if self.import_directory:
            directory = self.import_directory
            self.start('폴더 자료 가져오는 중…', lambda: library.import_folder(directory, category), self.data_changed)
        elif self.selected_imports:
            files = list(self.selected_imports)
            self.start('선택 자료 가져오는 중…', lambda: library.import_files(files, category), self.data_changed)
        else:
            QMessageBox.information(self, '자료 선택', '먼저 파일 또는 폴더를 선택하세요.')

    def make_connections(self, p):
        p.addWidget(QLabel('고급 · AI 연결 유지보수', objectName='title'))
        note = QLabel('MCP 연결은 설치할 때 등록합니다. AI 앱을 나중에 추가했거나 연결 복구가 필요한 경우에만 사용하세요.\n변경 후 해당 AI 앱을 완전히 종료하고 다시 실행하세요.')
        note.setWordWrap(True)
        p.addWidget(note)
        self.clients = QTreeWidget()
        self.clients.setHeaderLabels(['선택 / AI 클라이언트', '설치 감지', 'MCP 설정', '안내'])
        self.clients.setColumnWidth(0, 235)
        self.clients.setColumnWidth(1, 90)
        self.clients.setColumnWidth(2, 90)
        p.addWidget(self.clients, 1)
        note = QLabel('자동 설치는 선택한 앱에만 실행됩니다. 인터넷과 각 서비스 계정 로그인이 필요합니다.\nGemini는 CLI를 지원합니다. Gemini 웹/데스크톱 자동 등록은 제공하지 않습니다.\nMCP 등록됨은 AI의 실제 호출 성공을 뜻하지 않습니다. 아래 서버 진단으로 프로토콜을 확인할 수 있습니다.')
        note.setWordWrap(True)
        p.addWidget(note)
        p.addLayout(self.row(self.button('상태 확인', self.refresh_clients), self.button('선택 앱 설치', lambda: self.apply_clients('install')), self.button('선택 MCP 등록', lambda: self.apply_clients('register'), True), self.button('선택 등록 해제', lambda: self.apply_clients('remove'))))
        p.addLayout(self.row(self.button('MCP 서버 진단', self.diagnose), self.button('연결 설정 복사', self.copy_connection),
                            self.button('Node.js LTS 설치 (CLI용)', lambda: self.start('Node.js LTS 설치 중…', integrations.install_prerequisites)),
                            self.button('Codex Desktop 설치 안내', lambda: QDesktopServices.openUrl(QUrl('https://developers.openai.com/codex/app/windows/')))))

    def show_settings(self):
        self.settings_pages.setCurrentIndex(0)
        self.pages.setCurrentIndex(3)

    def show_advanced_settings(self):
        self.refresh_clients()
        self.settings_pages.setCurrentIndex(1)

    def refresh_clients(self):
        self.clients.clear()
        for client in integrations.clients():
            item = QTreeWidgetItem([client['label'], '감지됨' if client['detected'] else '미감지', '등록됨' if client['registered'] else '미등록', client['detail']])
            item.setCheckState(0, Qt.CheckState.Unchecked)
            item.setData(0, Qt.ItemDataRole.UserRole, client)
            self.clients.addTopLevelItem(item)

    def apply_clients(self, operation):
        selected = [self.clients.topLevelItem(n).data(0, Qt.ItemDataRole.UserRole) for n in range(self.clients.topLevelItemCount()) if self.clients.topLevelItem(n).checkState(0) == Qt.CheckState.Checked]
        if not selected:
            QMessageBox.information(self, 'AI 선택', '작업할 AI 클라이언트를 체크하세요.')
            return
        def task():
            results = []
            for client in selected:
                try:
                    value = integrations.install(client['id']) if operation == 'install' else integrations.register(client['id'], remove=operation == 'remove')
                    results.append(f"{client['label']}: {value}")
                except Exception as exc:
                    results.append(f"{client['label']}: 실패 · {exc}")
            return results
        def done(result):
            self.report(result)
            self.refresh_clients()
        self.start('AI 클라이언트 설정 작업 중…', task, done)

    def copy_connection(self):
        command, args = integrations.command()
        QApplication.clipboard().setText(json.dumps({'mcpServers': {paths.APP_NAME: {'command': command, 'args': args}}}, ensure_ascii=False, indent=2))
        self.statusBar().showMessage('JSON 연결 설정 복사 완료 · Codex는 TOML 형식이므로 자동 등록을 사용하세요')

    def diagnose(self):
        from diagnostics import check_mcp
        self.start('MCP 서버 시작 및 도구 목록 확인 중…', check_mcp)

    def make_settings(self):
        container = self.page('설정', '내 API 키와 자료 위치를 설정합니다. 키는 이 PC의 사용자 설정에 저장되며 배포 파일에 포함되지 않습니다.')
        self.settings_pages = QStackedWidget()
        container.addWidget(self.settings_pages, 1)
        general = QWidget()
        p = QVBoxLayout(general)
        p.setContentsMargins(0, 0, 0, 0)
        p.setSpacing(16)
        self.settings_pages.addWidget(general)
        form = QFormLayout()
        form.setVerticalSpacing(16)
        self.key = QLineEdit(paths.get_oc_key())
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText('법제처 OPEN API OC 값')
        keybox = QWidget()
        kl = QHBoxLayout(keybox)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.addWidget(self.key)
        show = QCheckBox('표시')
        show.toggled.connect(lambda enabled: self.key.setEchoMode(QLineEdit.EchoMode.Normal if enabled else QLineEdit.EchoMode.Password))
        kl.addWidget(show)
        form.addRow('법제처 OC 키', keybox)
        self.directory = QLineEdit(paths.get_data_dir())
        folderbox = QWidget()
        fl = QHBoxLayout(folderbox)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.directory)
        fl.addWidget(self.button('폴더 변경', self.choose_data_folder))
        form.addRow('법령 저장 폴더', folderbox)
        p.addLayout(form)
        p.addWidget(QLabel('저장 폴더 변경은 자료 이동이 아닙니다. 기존 자료는 원래 폴더에 유지됩니다.\n임의 파일은 “파일 가져오기”로 색인하세요. 이전 BimOn-Code의 data 폴더도 가져올 수 있습니다.\n변경 후 실행 중인 AI 클라이언트를 재시작하면 새 폴더를 사용합니다.\nOC 키는 로컬 설정 파일에 평문으로 저장됩니다. 공용 Windows 계정에서 공유하지 마세요.'))
        p.addLayout(self.row(self.button('설정 저장', self.save_settings, True), self.button('법제처 키 발급 안내', lambda: QDesktopServices.openUrl(QUrl('https://open.law.go.kr'))), self.button('자료 폴더 열기', self.open_folder)))
        p.addStretch()
        about = QLabel(f'{paths.APP_NAME}  v{paths.APP_VERSION}\nBIMON AI · 제작 {paths.APP_AUTHOR}\n문의: {paths.APP_CONTACT_EMAIL}\n© 2026 {paths.APP_AUTHOR}\n수집 자료의 시행일과 원문을 확인하여 사용하세요.')
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        p.addWidget(about)
        p.addWidget(self.button('고급 · AI 연결 추가 / 복구 / 진단', self.show_advanced_settings))
        advanced = QWidget()
        advanced_layout = QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(16)
        advanced_layout.addWidget(self.button('← 일반 설정으로', lambda: self.settings_pages.setCurrentIndex(0)))
        self.make_connections(advanced_layout)
        self.settings_pages.addWidget(advanced)

    def choose_data_folder(self):
        directory = QFileDialog.getExistingDirectory(self, '법령 저장 폴더', self.directory.text())
        if directory:
            self.directory.setText(directory)

    def save_settings(self):
        try:
            directory = Path(self.directory.text().strip()).expanduser()
            if not directory.is_absolute():
                raise ValueError('저장 폴더는 절대 경로로 입력하세요.')
            directory.mkdir(parents=True, exist_ok=True)
            import tempfile
            with tempfile.TemporaryFile(dir=directory):
                pass
            paths.save_config(oc_key=self.key.text().strip(), data_dir=str(directory.resolve()))
            self.catalog_key.setText(self.key.text().strip())
            self.key_state.setText('OC 키 저장됨' if paths.get_oc_key() else 'OC 키 미설정')
            self.report('설정 저장 완료 · AI 클라이언트를 재시작하면 변경된 저장 폴더가 반영됩니다.')
        except Exception as exc:
            self.failed(str(exc))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(paths.get_data_dir()))

    def closeEvent(self, event):
        if self.job:
            QMessageBox.information(self, '작업 진행 중', '자료 보호를 위해 현재 작업이 끝난 후 종료해 주세요.')
            event.ignore()
        else:
            event.accept()


def run(smoke_dir=None):
    app = QApplication.instance() or QApplication(sys.argv)
    paths.initialize()
    lock = QLockFile(str(Path(paths.USER_DIR) / 'desktop.lock'))
    if not lock.tryLock(0):
        QMessageBox.information(None, paths.APP_NAME, 'BimOn-Law가 이미 실행 중입니다. 열린 창을 확인하세요.')
        return 0
    app.setApplicationName(paths.APP_NAME)
    app.setFont(QFont('Malgun Gothic', 10))
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    if smoke_dir:
        destination = Path(smoke_dir)
        destination.mkdir(parents=True, exist_ok=True)
        def capture():
            if window.job:
                QTimer.singleShot(100, capture)
                return
            for index in range(window.pages.count()):
                window.pages.setCurrentIndex(index)
                app.processEvents()
                window.grab().save(str(destination / f'page-{index}.png'))
            window.show_advanced_settings()
            app.processEvents()
            window.grab().save(str(destination / 'settings-advanced.png'))
            window.close()
        QTimer.singleShot(400, capture)
        QTimer.singleShot(40000, lambda: app.exit(2))
    result = app.exec()
    lock.unlock()
    return result
