"""Shared per-user settings for the native console and stdio MCP process."""
import json
import os
from pathlib import Path
import sys
import tempfile

BASE_DIR = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else str(Path(__file__).resolve().parent.parent)
BUNDLE_DIR = getattr(sys, '_MEIPASS', BASE_DIR)
APP_NAME = 'BimOn-Law'
APP_TITLE = 'BimOn-Law · 법령 지식베이스'
APP_VERSION = '2.2.4'
APP_AUTHOR = 'JungGeun Park (소주장군)'
APP_CONTACT_EMAIL = 'sojunbeer119@gmail.com'
APP_REPO = 'https://github.com/General-Soju/Kor_Law'
USER_DIR = os.environ.get('BIMON_LAW_HOME') or str(Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local/share')) / APP_NAME)
CONFIG_PATH = os.path.join(USER_DIR, 'config.json')
TARGET_JSON_PATH = os.path.join(USER_DIR, 'target_laws.json')
DASHBOARD_HTML = os.path.join(BUNDLE_DIR, 'dashboard.html')


def read_config():
    if not os.path.isfile(CONFIG_PATH):
        return {}
    with open(CONFIG_PATH, encoding='utf-8-sig') as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError('설정 파일 형식이 올바르지 않습니다. 원본을 보존한 상태로 확인해 주세요.')
    return value


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_config(**changes):
    config = read_config()
    config.update(changes)
    write_json(CONFIG_PATH, config)


def get_data_dir():
    return str(Path(os.environ.get('BIMON_LAW_DATA') or read_config().get('data_dir') or Path(USER_DIR) / 'data').expanduser().resolve())


DATA_DIR = get_data_dir()


def initialize():
    Path(USER_DIR).mkdir(parents=True, exist_ok=True)
    Path(get_data_dir()).mkdir(parents=True, exist_ok=True)
    if not Path(TARGET_JSON_PATH).exists():
        write_json(TARGET_JSON_PATH, {})


def get_oc_key():
    return (os.environ.get('KOR_LAW_OC') or read_config().get('oc_key') or '').strip()


def set_oc_key(key):
    save_config(oc_key=(key or '').strip())
