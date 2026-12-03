# BimOn-Law

**필요한 법령을 직접 수집·관리하고, AI가 같은 자료를 근거로 검토하도록 연결하는 Windows 프로그램입니다.**

BIMON AI 제품군 · 현재 버전 **2.2.4** · Windows x64

법령 관리 화면과 로컬 MCP 서버를 제공합니다. 특정 BIM 프로그램에 종속되지 않으며, 모델링·형상 생성은 연결된 외부 프로그램의 역할입니다.

제작: **JungGeun Park (소주장군)** · 저장소: https://github.com/General-Soju/Kor_Law

문의: **[sojunbeer119@gmail.com](mailto:sojunbeer119@gmail.com)** · © 2026 JungGeun Park (소주장군)

## 다운로드

**[Windows 설치 파일 받기 — v2.2.4](https://github.com/General-Soju/Kor_Law/releases/download/v2.2.4/BimOn-Law_Setup_2.2.4.exe)** · [SHA-256 확인 파일](https://github.com/General-Soju/Kor_Law/releases/download/v2.2.4/BimOn-Law_Setup_2.2.4.exe.sha256)

다른 버전과 변경 사항은 [Releases](https://github.com/General-Soju/Kor_Law/releases)에서 확인하세요. 소스 ZIP의 Code → Download ZIP은 설치 파일이 아닙니다.

## 설치와 첫 실행

1. `BimOn-Law_Setup_2.2.4.exe`를 실행합니다. Python을 별도로 설치할 필요가 없습니다.
2. AI 앱 설치와 MCP 연결 등록 항목을 각각 선택합니다. 설치가 감지된 연결만 기본 체크하며, 무인 설치에서는 자동 선택하지 않습니다.
3. 시작 메뉴의 **BimOn-Law**를 실행합니다. 브라우저나 로컬 웹 서버 없이 독립 창이 열립니다.
4. **설정**에서 저장 폴더를 지정합니다. API 다운로드를 쓸 경우 자신의 법제처 OC 키를 입력합니다. 키 발급: https://open.law.go.kr
5. **파일 가져오기**에서 자료를 추가하거나 **수집 관리**에서 제목을 검색하고 기관별로 체크하여 선택한 본문만 수집합니다.
6. AI 앱을 완전히 종료하고 다시 실행합니다. **설정 → 고급 → MCP 서버 진단**으로 서버 초기화·도구 목록·자료 조회를 시험할 수 있습니다. AI 앱의 자체 도구 허용과 로그인은 해당 앱에서 진행합니다.

설치 파일에는 GUI `BimOn-Law.exe`, stdio 서버 `BimOn-Law-MCP.exe`와 실행 라이브러리가 포함됩니다. 사용자 API 키와 법령 데이터는 포함하지 않습니다. 단일 exe만 떼어 복사하면 실행되지 않으므로 인스톨러로 배포하세요.

처음 설치한 사용자는 직접 자료를 수집하거나 가져와야 합니다. 현재 설치 파일에는 코드서명이 적용되지 않아 Windows에서 미확인 게시자 경고가 표시될 수 있습니다. 출처와 SHA-256 값을 확인하세요.

## 화면과 자료 관리

| 화면 | 기능 |
| --- | --- |
| 법령 열람 | 분류 → 법령 → 조문 트리, 자연 숫자 정렬, 통합 검색·분류 필터, 본문 강조·이전/다음 조문·글자 크기·줄간격 |
| 수집 관리 | 보유 법령·문서 수·시행일 확인, 기존 분류에서 선택 갱신, 새 법령 검색·보유 표시·선택 다운로드 |
| 파일 가져오기 | MD/TXT/텍스트 PDF/법제처 XML 파일 또는 폴더 가져오기 |
| 설정 | OC 키 숨김 입력, 저장 폴더 변경, 제작자·버전. 고급에서 AI 연결 추가·복구·진단 |

- 본문 하단에서 글자 14/16/18/20px와 줄간격 1.5/1.7/1.9를 선택합니다. 선택은 자동 저장됩니다. 기본은 16px·1.7이며 원문은 변경하지 않습니다.
- PDF는 텍스트 추출만 지원합니다. 스캔 PDF OCR 및 HWP/HWPX 변환은 지원하지 않습니다.
- 일반 XML은 받지 않으며 법제처 상세 응답 구조를 검사합니다.
- 원본과 SHA-256·가져온 시각·출처를 함께 보관합니다. 같은 내용은 건너뛰고 이름만 같은 다른 자료는 별도 보관합니다.
- API 갱신은 개별 법령을 임시 폴더에서 검증한 뒤 교체하고 실패 시 이전 자료를 복구합니다. 다운로드와 가져오기는 백그라운드에서 실행됩니다.
- 파일 한 개 32MiB, 추출 텍스트 16MiB, PDF 2,000페이지 제한입니다. 제목 검색은 최대 100페이지(10,000건)이며 초과 시 검색어를 좁혀야 합니다.

## AI별 지원

MCP 서버 등록 이름은 **`BimOn-Law`**입니다.

| 대상 | 앱 설치 | 로컬 MCP 등록 |
| --- | --- | --- |
| Claude Desktop | WinGet 선택 설치 | JSON 병합 |
| Claude Code CLI | WinGet 선택 설치 | 사용자 JSON 병합 |
| Codex Desktop / OpenAI | 공식 설치 안내 링크 | CLI와 공유하는 TOML 병합 |
| Codex CLI / OpenAI | Node.js/npm 선택 설치 | TOML 병합 |
| Gemini CLI | Node.js/npm 선택 설치 | 사용자 JSON 병합 |
| Gemini 웹/데스크톱 | 자동 설치·연결 대상 아님 | 지원을 주장하지 않음 |

Node.js LTS도 별도 체크/버튼으로 설치할 수 있습니다. WinGet은 Microsoft App Installer가 제공하며, 네트워크·권한·기업 정책에 따라 외부 앱 설치가 실패할 수 있습니다. 결과를 화면과 설치 로그에 표시합니다. 등록됨은 연결 설정이 있다는 뜻이며 AI의 실제 호출 성공과 구분합니다. 공식 근거 및 세부 경로는 [CLIENT_SUPPORT.md](docs/CLIENT_SUPPORT.md)에 있습니다.

기존 서버와 기타 설정을 보존하고 변경 전 날짜별 백업을 만듭니다. 손상된 설정 파일은 덮어쓰지 않습니다. 다른 위치의 동명 서버는 자동으로 덮어쓰거나 제거하지 않습니다. 구 BimOn-Code 항목이 남아 있으면 해당 클라이언트에서 구 항목을 별도로 해제할 수 있습니다.

## 설정과 데이터 위치

기본 설정: `%LOCALAPPDATA%\BimOn-Law\config.json`

기본 자료: `%LOCALAPPDATA%\BimOn-Law\data`

수집 목록: `%LOCALAPPDATA%\BimOn-Law\target_laws.json`

앱 설치: `%LOCALAPPDATA%\Programs\BimOn-Law`

OC 키는 사용자 설정 파일에 평문 저장되며 `KOR_LAW_OC` 환경변수가 우선합니다. 데이터 폴더 변경은 기존 자료를 이동하지 않습니다. 구 BimOn-Code의 `data` 폴더를 저장 폴더로 선택하면 기존 구조를 그대로 조회할 수 있습니다. 단, 해당 폴더가 구 앱 설치 경로 안에 있다면 구 앱 제거 전에 안전한 사용자 폴더로 복사하세요. BimOn-Law 제거는 기본 사용자 자료·설정을 지우지 않습니다. 임의로 설치 폴더 안을 자료 폴더로 지정하지 마세요.

MCP는 AI 클라이언트가 필요할 때 별도 프로세스로 실행합니다. 관리 창을 닫아도 이미 실행 중인 MCP는 유지됩니다. 자료 폴더 변경 후 AI를 재시작하면 모든 도구에 새 경로가 적용됩니다. 설정 API는 웹으로 노출하지 않습니다.

법제처 수집 시 해당 API에 요청을 보냅니다. AI 도구가 반환하는 법령 내용은 연결된 AI 서비스에 전달될 수 있습니다. 법령의 시행일·공식 원문을 확인하세요. AI 답변과 일부 기본값을 사용하는 수치 계산은 검토 보조 자료이며 최신 법령을 자동 보증하지 않습니다. [보안 및 배포 안내](SECURITY.md)를 참고하세요.

## 개발과 빌드

공개 저장소에는 `src/` 주요 소스, `assets/` 아이콘, `packaging/` 빌드·라이선스 자료, `tests/` 검증 코드와 사용자 안내를 관리합니다. 설치 파일은 Releases에 별도로 제공합니다. 개인 설정·수집 데이터·내부 작업 기록·빌드 임시 파일은 저장소에 포함하지 않습니다.

Python 3.14 Windows x64에서 검증합니다.

```powershell
python -m pip install -r requirements-build.txt
python main.py
python main.py mcp
python main.py diagnose
python main.py register-mcp --clients claude-desktop,codex-cli,gemini-cli
python -m pytest tests/test_library.py tests/test_integrations.py tests/test_setback.py -q
python tests/smoke_desktop.py
packaging\build_installer.bat
```

Inno Setup 6가 필요합니다. 결과: `packaging/Output/BimOn-Law_Setup_2.2.4.exe`.
정식 빌드는 `packaging\build_installer.bat`를 사용하세요. 별도 `.venv-release`에 `requirements-release-lock.txt`의 버전을 설치하고, 압축 내부의 비밀정보·개인 경로 검사에 통과한 경우에만 설치 파일을 만듭니다. 의존성 취약점 DB 검사는 릴리스마다 별도로 갱신해야 합니다.
빌드에 사용자 `config.json`, `data`, `target_laws.json`을 복사하지 않습니다.
`BIMON_LAW_HOME`, `BIMON_LAW_DATA`, `BIMON_INTEGRATION_HOME`은 격리 시험용 경로 재정의입니다. 마지막 변수가 설정되어 있으면 외부 AI 앱 설치를 차단합니다.

원본 아이콘은 `assets/bimon-law.svg`, Windows 아이콘은 `icon.ico`입니다. 오픈소스 고지문은 [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)에 있습니다.

## 화면 사용 안내

평소 사용하는 메뉴는 법령 열람·수집 관리·파일 가져오기이며 설정만 하단 보조 메뉴에 둡니다. AI 연결은 설치 과정에서 처리하며, 추가·복구·진단은 설정의 고급 화면에서 사용합니다. 작업 내역은 상태줄에서 펼칩니다. 자료를 처음 읽은 뒤 통합 검색은 메모리에서 수행합니다. 외부에서 파일을 추가·변경했으면 **목록 새로고침**을 누르세요. 앱에서 수집·가져오기한 자료는 자동으로 새로고침합니다. 본문은 Markdown을 표시하고 일반 텍스트의 줄바꿈은 보존합니다. 문서에 포함된 이미지·링크는 자동으로 외부 자료를 열지 않습니다.
