# ⚡ 전기 설비 관리 시스템 v1.3.0

사내 LAN용 전기 설비(변전실·변압기·메인판넬·서브판넬·발전기·UPS·외등설비·피뢰설비·기타 ...) 관리 웹 프로그램.
Python 3 표준 라이브러리(`http.server` + `sqlite3`)만 사용하며, Windows용 Python 3.12 포터블이 `python/` 폴더에 함께 들어 있습니다.

## 실행

```bat
서버시작.bat
```

또는 검은 콘솔 창 없이 백그라운드로 실행하려면 **`배경실행.vbs`** 더블클릭 (브라우저가 자동으로 열림),
종료는 **`서버종료.bat`** 더블클릭 (`data\server.pid` 를 읽어 `taskkill /PID <pid> /F` 실행).

또는

```bash
python server.py --port 8080 --host 0.0.0.0 --db data/facility.db
```

- 기본 주소: http://localhost:8080 (동료 PC는 `http://<서버 PC IP>:8080`)
- 사용법은 `사용설명서.txt` 참고.

## v1.3.0 변경 사항 (v1.3)

### 1. 설비 항목 No-Code 동적 설정 (`📋 항목 설정`)

- 상단 툴바 **`📋 항목 설정`** 버튼(설비 추가·수정 모달 안에도 바로 가기 버튼)에서
  설비에 표시할 항목을 화면에서 직접 켜고 끄거나, 새 항목을 추가·이름 변경·삭제할 수 있습니다.
- **핵심 항목(항상 필수)**: `설비명`(name), `설비코드`(code), `구분`(category), `상위설비`(parent_id), `상태`(status)
- **기본 항목(표시/숨김·이름 변경 가능)**: `설치위치`(location), `전압`(voltage), `용량`(capacity), `정격전류`(current_rating),
  `최근 점검일`(last_inspected), `차기 점검일`(next_inspection), `비고`(notes) — 기본 모두 표시.
  · 한 번 클릭으로 `최근 점검일`·`차기 점검일` 등을 숨길 수 있습니다.
- **사용자 항목**: `{ key: "cf_...", label: "제조사", type: "text|number|date|select", options: [...], visible: true, custom: true }`
  · 예) 제조사(텍스트), 설치연도(숫자), 절연저항(숫자), 전압등급(선택목록), 설치일(날짜). 최대 30개.
  · 입력 형식: 텍스트 / 숫자 / 날짜 / 선택목록(쉼표로 구분한 항목, 최대 100개).
  · 사용자 항목을 삭제하면 모든 설비에 입력된 그 항목 값도 함께 정리됩니다.
  · 이름은 40자 이하, 핵심·기본 항목 이름과 겹칠 수 없습니다.
- **저장**: `data/settings.json` 의 `equipment_fields` (`{ builtin: { key: {visible, label} }, custom: [...] }`).
  재시작 후에도 유지, `GET/PUT /api/settings` 로도 조회·변경 가능.
- **반영 위치**
  · 설비 추가·수정 모달: `visible` 인 기본 항목 + `visible` 인 사용자 항목만 표시
  · 설비 트리 열·상세 패널: 숨긴 항목은 열/정보 모두에서 빠지고, 표시 중인 사용자 항목은 열과 상세 정보에 표시
  · 전체 검색: `custom_fields` 값까지 검색 (`/api/equipment?q=...` 서버 검색 + 프론트 필터)
  · CSV 내보내기·표준 양식·일괄 가져오기: **현재 표시 중인 기본 항목 + 표시 중인 사용자 항목**만 포함
  · 일괄 가져오기 AI 변환 프롬프트: 현재 표시 중인 항목 기준 머리글과 열 설명을 동적으로 생성
- **대시보드**: `차기 점검일`을 숨기면 `next_inspection` 날짜 기준 경고(기한 경과·임박)는 집계하지 않고
  `상태 ∈ {점검필요, 고장}` 만 경고합니다 (`alert.overdue`·`upcoming` 도 0).
- **DB**: `equipment.custom_fields TEXT NOT NULL DEFAULT '{}'` 추가.
  기존 DB 는 시작 시 `ALTER TABLE equipment ADD COLUMN custom_fields TEXT NOT NULL DEFAULT '{}'` 로 자동 마이그레이션.
  설비 CRUD API 는 `custom_fields` dict 를 받고 돌려줍니다 (PUT 시 보낸 키만 갱슈·빈 값은 키 삭제, 안 보낸 키는 기존 값 유지 — 숨김 폼에서 안전).
- **CSV**
  · `/api/import/template?type=equipment`: 표시 중인 기본 항목(`설치위치,전압,용량,정격전류,상태,최근점검일,차기점검일`, `비고` 등) + 표시 중인 사용자 항목 머리글, 형식별 예시값
  · `/api/export/csv?type=equipment`: 숨긴 기본 항목 열 제외, 표시 중인 사용자 항목 열 추가 (머리글 = 사용자 항목 이름)
  · `/api/import/csv`: 표시 중인 기본 항목 + 사용자 항목 열 인식. 사용자 항목은 형식별 검사(숫자/날짜/선택목록 경고), 빈 칸은 업서트 시 기존 값 유지.
    기본 항목 이름을 바꾼 경우 바뀐 이름과 예전 기본 머리글 둘 다 인식.
- **API**
  | 메서드 | 경로 | 설명 |
  |---|---|---|
  | GET | `/api/fields` | `{ok, core_fields, builtin_fields, custom_fields, fields}` (열림) |
  | PUT | `/api/fields` | `{builtin?: {...}, custom?: [...]}` 변경 (편집 잠금 시 `X-Edit-Token` 필요) |
  | GET/PUT | `/api/settings` | `equipment_fields` 포함 |

### 2. 백그라운드 실행 · 깔끔한 종료 (v1.3)

- `app_server/handlers.py` `main()`: 서버 시작 시 `data/server.pid` 에 실행 중인 PID 기록, 정상 종료 시(`Ctrl+C` 등)
  자기 PID 일 때만 해당 파일 삭제. 포트 충돌 등으로 시작 실패하면 PID 파일을 건드리지 않습니다.
- **`배경실행.vbs`** (100% 순수 ASCII, CRLF): `WScript.Shell.Run ..., 0, False` 로 검은 `cmd` 창 없이
  `python\python.exe server.py --open` 실행 (없으면 `python` / `py -3` 대체), 브라우저가 자동으로 열립니다.
- **`서버종료.bat`** (100% 순수 ASCII, CRLF): `data\server.pid` 를 읽어 `taskkill /PID <pid> /F` 로 종료하고 PID 파일 삭제.
- **`서버시작.bat`** 유지 (로그를 보며 실행할 때).

### 3. 테스트

- v1.3 기준 **55개** 통합 테스트 모두 통과 (`python3 tests/test_server.py -v`).
  기존 43개 + v1.3 12개: `/api/fields` 기본 설정·토글·이름 변경·재시작 유지, 대시보드 경고 계산(차기 점검일 숨김),
  사용자 항목 추가/수정/삭제·검증, 설비 CRUD·검색 `custom_fields`, CSV 양식·내보내기·가져오기(숨김/사용자 항목·타입 검사),
  DB 마이그레이션, 편집 잠금 보호, 정적 파일·DOM ID 교차 확인·JS 문법(esprima), PID 파일 생성/삭제, VBS/BAT ASCII·CRLF 검사.

## v1.2.1 변경 사항

- **Windows 실행 파일 `서버시작.bat` 수정**: 한글 Windows `cmd.exe`(CP949)에서 한글 주석·`echo` 문 때문에 창이 바로 닫히던 문제를 해결. `서버시작.bat`을 **순수 ASCII(CRLF)** 로 다시 작성하고, 중첩 `if (...)` 블록 대신 단순 `goto` 구조로 정리.
- `APP_VERSION`을 `1.2.1`로 올리고 화면 표시 버전도 `v1.2.1`로 통일 (기능 변경 없음).

## v1.2 변경 사항

### 1. 모듈 분리 (깨끗한 구조)

**백엔드 — `app_server/` 패키지 + 얇은 `server.py` 런처**

| 파일 | 역할 |
|---|---|
| `server.py` | CLI 진입점만 담당 (`--port`, `--host`, `--db`, `--settings`, `--open`, `--no-seed`). 포터블 Python 환경에서도 `app_server`를 찾도록 `sys.path` 보정 후 `app_server.main()` 호출 |
| `app_server/config.py` | `APP_VERSION = "1.3.0"`, 기본 설비 분류(`DEFAULT_CATEGORIES`), 설비 항목 기본 정의(`EQUIPMENT_CORE_FIELDS`, `EQUIPMENT_BUILTIN_FIELD_DEFS`), 상태·작업 구분, CSV 양식, 백업·잠금 상수, 경로, 정적 MIME 표 |
| `app_server/common.py` | `ApiError`, 날짜·숫자·문자열 파싱/검증, 설비 분류 목록 정리·검증, LAN IP 조회, UTF-8 BOM CSV 바이트 |
| `app_server/db.py` | SQLite(WAL) 연결·스키마·샘플 시드(`Database`), 설비 계층·부품·재고·이력 CRUD, 대시보드, 샘플 관리, 분류 조회/변경(`FacilityStore`) |
| `app_server/auth.py` | 편집 비밀번호 해시(SHA-256 + salt)와 해제 토큰(`EditAuth`, 12시간, 메모리 보관) |
| `app_server/backup.py` | `data/settings.json` 영속화(백업 설정 + 비밀번호 해시 + **`categories` 분류 목록**), 2차 드라이브 자동 백업 워커·정리(`BackupManager`) |
| `app_server/csv_io.py` | UTF-8 BOM CSV 내보내기·표준 양식, 2-pass 설비/부품/이력 일괄 가져오기(미리보기 → 원자적 등록, 새 구분 자동 등록) |
| `app_server/handlers.py` | `ThreadingHTTPServer` 라우팅, 정적 파일 제공(`/static/css`, `/static/js` + `/css`, `/js` 별칭, 경로 이탈 차단, `text/css`·`application/javascript` 고정), 다운로드, 편집 잠금 검사, `main()` |

**프론트엔드 — `static/` (HTML은 화면 틀만, 인라인 `<style>`/`<script>` 없음)**

| 파일 | 역할 |
|---|---|
| `static/index.html` | 화면 레이아웃·모달 컨테이너만 (약 190줄). CSS 1개 + JS 모듈 8개를 순서대로 로드 |
| `static/css/style.css` | v1.1의 모든 스타일 + v1.2 분류 관리/트리 버튼 스타일 |
| `static/js/state.js` | 공통 상수·전역 `EFM.state`·DOM/문자열 유틸·배지·토스트·모달 공통 틀·분류 도우미 |
| `static/js/api.js` | `fetch` 래퍼(`EFM.api`, 401 편집 잠금 처리) · `refreshAll`/`refreshSettings`/`refreshCategories` · 서버 정보·LAN 배지 |
| `static/js/equipment.js` | 설비 트리(접기/펼치기, **모두 펼치기/접기**), 상세 패널, 설비 모달(구분 선택 + **＋ 분류 빠른 추가**), **🏷️ 설비 분류 관리 모달**, 필터 선택 목록 |
| `static/js/parts.js` | 부품·재고 목록, 부품 모달, 재고 조정 모달 |
| `static/js/logs.js` | 유지보수 이력 목록, 기록 모달(재고 자동 차감), 작업자 이름 |
| `static/js/import_csv.js` | 일괄 가져오기 모달, 표준 양식·AI 변환 프롬프트(**현재 분류 목록 동적 반영**), 미리보기·커밋 |
| `static/js/settings_auth.js` | 백업 설정 모달·배지, 편집 잠금 모달·배지, 샘플 데이터 관리 |
| `static/js/app.js` | 대시보드 카드·탭 렌더, `renderAll` 오케스트레이션, 이벤트 연결, 30초/60초 자동 새로고침(`init`) |

### 2. 사용자 확장형 설비 분류 (`🏷️ 설비 분류`)

- 기본 분류: `변전실, 변압기, 메인판넬, 서브판넬, 발전기, UPS, 외등설비, 피뢰설비, 기타`
  (v1.1의 5개 분류에 발전기·UPS·외등설비·피뢰설비 추가)
- 상단 툴바 **`🏷️ 설비 분류`** 버튼 → 분류 목록(분류별 사용 설비 수, 기본/사용자 표시)과 삭제, 새 분류 추가(Enter).
  설비 추가·수정 모달의 "구분" 옆 **`＋ 분류`** 버튼으로도 바로 추가할 수 있고 추가한 분류가 자동 선택됩니다.
- 분류 목록은 `data/settings.json`의 `categories`에 저장되어 재시작 후에도 유지됩니다.
- 규칙
  - 앞뒤 공백 제거·중복 제거, 이름 40자 이하, 최대 100개, 최소 1개 유지.
  - **설비에서 사용 중인 분류는 삭제 불가** (`409`, `in_use` 개수 포함). 먼저 설비 분류를 바꿔야 함.
  - 기본 분류 `기타`는 삭제 불가(`400`).
  - 목록에 없는 구분을 이미 쓰는 설비가 있으면 응답의 `other_in_use`로 알려 주고, UI에서 `＋ 목록에 추가` 가능.
- 반영 위치: 설비 추가·수정의 구분 목록, 설비 트리 구분 필터, 일괄 가져오기 AI 프롬프트의 구분 목록.
- CSV 일괄 가져오기: 설정된 분류는 경고 없이 통과, 목록에 없던 구분은 주의(warning)만 띄우고 등록 시 **새 분류로 자동 추가**(`categories_added`). 미리보기(`dry_run`)는 설정을 바꾸지 않음(`new_categories`로 예고만).
- 편집 잠금이 켜져 있으면 `PUT /api/categories` · `PUT /api/settings` 모두 `X-Edit-Token` 필요(없으면 `401`), `GET /api/categories`는 열림.

API:

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/categories` | `{ok, categories, default_categories, custom_categories, protected, usage{분류:설비수}, other_in_use{}}` |
| PUT | `/api/categories` | `{categories: ["변전실", ..., "축전지반"]}` 전체 목록 교체 → 같은 형식 응답(`changed:true`) |
| PUT | `/api/settings` | `{categories:[...]}`로도 변경 가능(같은 검증). 기존 백업·잠금 설정과 함께 사용 |

### 3. 설비 트리 모두 펼치기 / 모두 접기

- 설비 트리 필터 줄에 **`⊞ 모두 펼치기`** (`#expandAllBtn`) / **`⊟ 모두 접기`** (`#collapseAllBtn`) 버튼 추가.
- 접힌 상태가 없으면 `모두 접기` 비활성, 하위 설비가 없으면 `모두 펼치기` 비활성.
- 1,100대 이상 규모를 고려해 부모 집합·하위 집합 계산을 한 번의 순회로 처리(기존 `O(n²)` 루프 제거).
- `모두 접기` 후에는 30초 자동 새로고침이 와도 다시 펼쳐지지 않습니다.

### 4. v1.1 기능 그대로 유지

- 대시보드 카드, 설비 트리 + 상세 패널, 부품·재고(입·출고/조정), 유지보수 이력(원자적 재고 차감),
  CSV 내보내기, 일괄 가져오기 + AI 변환 프롬프트, 편집 비밀번호 잠금, 자동 2차 드라이브 백업,
  샘플 데이터 관리, 내 작업자 이름, LAN 접속 배지.

## API 요약 (v1.1 + v1.2)

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/ping`, `/api/server-info`, `/api/auth/status` | 상태·서버 정보·잠금 상태 |
| GET | `/api/dashboard`, `/api/equipment[/id]`, `/api/parts[/id]`, `/api/logs[/id]` | 조회 |
| POST/PUT/DELETE | `/api/equipment[...]`, `/api/parts[...]`, `/api/parts/{id}/adjust`, `/api/logs/{id}` | 편집(잠금 시 토큰 필요) |
| GET | `/api/export/csv?type=equipment\|parts\|logs` | UTF-8 BOM CSV 내보내기 |
| GET | `/api/backup?format=db\|json` | DB/JSON 백업 다운로드 |
| GET/POST | `/api/settings`, `/api/backup/now`, `/api/sample/load`, `/api/sample/clear` | 설정·백업·샘플 |
| GET | `/api/import/template?type=...` | 표준 CSV 양식(UTF-8 BOM) |
| POST | `/api/import/csv` | `{type, csv_text, mode:"upsert"\|"skip", dry_run, deduct_stock?}` |
| GET/PUT | `/api/categories` | 설비 분류 목록 조회·변경 (v1.2) |
| GET/PUT | `/api/fields` | 설비 항목 설정 조회·변경 (v1.3) |
| POST | `/api/auth/unlock`, `/api/auth/lock` | 편집 잠금 해제 토큰 발급/폐기 |
| GET | `/static/index.html`, `/static/css/*`, `/static/js/*` (+ `/css/*`, `/js/*` 별칭) | 화면·정적 모듈 |

편집 잠금: 잠금이 켜지면 모든 `POST/PUT/DELETE`(인증 경로 제외)는 `X-Edit-Token` 필요. 없거나 틀리면 `401 {"error":"편집 잠금이 켜져 있습니다. 비밀번호를 입력해 주세요.","edit_lock_enabled":true}`. 비밀번호는 `data/settings.json`에 `edit_password_salt` + `edit_password_hash`(SHA-256(salt:pw))로만 저장하며 응답에 절대 포함하지 않음.

## 테스트

```bash
python3 tests/test_server.py -v
```

v1.2 기준 **43개** 통합 테스트 모두 통과:
- 기존 34개(v1.0 17 + v1.1 일괄 가져오기 13 + 편집 잠금 4) — v1.2 모듈 구조에 맞게 정적 파일 검사 항목만 갱신
- 추가 9개: CSS/JS 모듈 MIME·별칭 경로·404, v1.1 기능 문자열 보존, 경로 이탈 차단 확장(`/static`·`/css`·`/js`),
  HTML↔JS DOM ID 교차 확인, 기본 분류(발전기·UPS·외등설비·피뢰설비), 사용자 분류 추가→설비 등록→CSV→재시작 유지,
  분류 삭제 규칙(사용 중 409 / 기타 400), 요청 검증, `/api/settings` 경로, 편집 잠금의 분류 변경 보호

## 폴더 구성

```
server.py              얇은 CLI 진입점 (app_server.main 호출)
app_server/            백엔드 패키지 (config, common, db, auth, backup, csv_io, handlers)
static/index.html      화면 틀 (HTML, 인라인 스타일·스크립트 없음)
static/css/style.css   스타일
static/js/*.js         기능별 모듈 (state, api, equipment, parts, logs, import_csv, settings_auth, app)
python/                Windows용 Python 3.12 포터블
data/                  facility.db, settings.json, server.pid (실행 중에만)
tests/test_server.py   통합 테스트 (55개)
사용설명서.txt          사용자용 설명서
서버시작.bat            Windows 실행 파일 (콘솔 창에 로그 표시)
배경실행.vbs            검은 창 없이 백그라운드 실행 (브라우저 자동 열림, v1.3)
서버종료.bat            실행 중인 서버 종료 (data\server.pid 사용, v1.3)
README.md              개발·시험 메모
```
