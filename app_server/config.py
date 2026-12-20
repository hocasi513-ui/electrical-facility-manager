# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — 설정 상수 모음
--------------------------------------------------------------------
경로, 버전, 설비 상태, 설비 분류(기본값), 작업 구분, CSV 가져오기 양식,
백업·편집 잠금 관련 상수를 한곳에 모은다.
"""

from __future__ import annotations

import os
import re

APP_NAME = "전기 설비 관리 시스템"
APP_VERSION = "1.3.0"

# 프로젝트 루트 (app_server/ 의 부모 폴더)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "facility.db")

EQUIPMENT_STATUSES = ["정상", "점검필요", "고장", "대기"]

# v1.2 — 설비 분류(구분) 기본 목록. 사용자가 화면에서 언제든 추가·삭제할 수 있고,
# 실제 목록은 data/settings.json 의 categories 에 저장된다.
DEFAULT_CATEGORIES = [
    "변전실", "변압기", "메인판넬", "서브판넬",
    "발전기", "UPS", "외등설비", "피뢰설비", "기타",
]
# v1.1 호환 별칭
EQUIPMENT_CATEGORIES = list(DEFAULT_CATEGORIES)

# ----------------------------------------------------------------------
#  v1.3 — 설비 항목(필드) 동적 설정 (No-Code)
# ----------------------------------------------------------------------
# 항상 존재하는 핵심 항목 (표시/숨김 대상이 아니며 필수)
EQUIPMENT_CORE_FIELDS = [
    {"key": "name", "label": "설비명"},
    {"key": "code", "label": "설비코드"},
    {"key": "category", "label": "구분"},
    {"key": "parent_id", "label": "상위설비"},
    {"key": "status", "label": "상태"},
]

# 기본(내장) 항목 — 표시/숨김(visible)과 이름(label)을 사용자가 바꿀 수 있다.
# import_header: 가져오기 양식 기본 머리글 / export_header: 내보내기 기본 머리글
EQUIPMENT_BUILTIN_FIELD_DEFS = [
    {"key": "location", "label": "설치위치", "import_header": "설치위치", "export_header": "설치 위치", "visible": True},
    {"key": "voltage", "label": "전압", "import_header": "전압", "export_header": "전압", "visible": True},
    {"key": "capacity", "label": "용량", "import_header": "용량", "export_header": "용량", "visible": True},
    {"key": "current_rating", "label": "정격전류", "import_header": "정격전류", "export_header": "정격전류", "visible": True},
    {"key": "last_inspected", "label": "최근 점검일", "import_header": "최근점검일", "export_header": "최근 점검일", "visible": True},
    {"key": "next_inspection", "label": "차기 점검일", "import_header": "차기점검일", "export_header": "차기 점검일", "visible": True},
    {"key": "notes", "label": "비고", "import_header": "비고", "export_header": "비고", "visible": True},
]
EQUIPMENT_BUILTIN_FIELDS = EQUIPMENT_BUILTIN_FIELD_DEFS  # 별칭
EQUIPMENT_BUILTIN_KEYS = [f["key"] for f in EQUIPMENT_BUILTIN_FIELD_DEFS]

# 사용자 추가 항목 규칙
CUSTOM_FIELD_TYPES = ("text", "number", "date", "select")
CUSTOM_FIELD_TYPE_LABELS = {"text": "텍스트", "number": "숫자", "date": "날짜", "select": "선택목록"}
CUSTOM_FIELD_MAX_COUNT = 30
CUSTOM_FIELD_LABEL_MAX_LEN = 40
CUSTOM_FIELD_OPTIONS_MAX = 100
CUSTOM_FIELD_OPTION_MAX_LEN = 60
CUSTOM_FIELD_VALUE_MAX_LEN = 500
CUSTOM_FIELD_KEY_PREFIX = "cf_"

# 설비 분류 관리 규칙
CATEGORY_MAX_LEN = 40          # 분류 이름 최대 길이
CATEGORY_MAX_COUNT = 100       # 등록 가능한 분류 최대 개수
PROTECTED_CATEGORIES = ["기타"]  # 삭제할 수 없는 기본 분류(분류 미지정 시 기본값)

WORK_TYPES = ["정기점검", "부품교체", "고장수리", "예방정비", "측정시험"]
UPCOMING_DAYS = 14

# ----------------------------------------------------------------------
#  CSV 일괄 가져오기 (v1.1)
# ----------------------------------------------------------------------
IMPORT_TYPES = ("equipment", "parts", "logs")

IMPORT_HEADERS = {
    "equipment": ["설비코드", "설비명", "구분", "상위설비코드", "설치위치", "전압", "용량", "정격전류",
                  "상태", "최근점검일", "차기점검일", "비고"],
    "parts": ["부품명", "품목", "규격", "연결설비코드", "장착수량", "예비재고", "최소재고", "보관위치", "비고"],
    "logs": ["작업일", "설비코드", "작업구분", "작업자", "작업내용", "사용부품명", "사용수량", "비고"],
}

# 머리글에 반드시 있어야 하는 열 (나머지 열은 비어 있어도 양식 누락으로 보지 않음)
REQUIRED_IMPORT_HEADERS = {
    "equipment": ["설비코드", "설비명"],
    "parts": ["부품명"],
    "logs": ["작업일", "작업내용"],
}

IMPORT_TEMPLATE_FILES = {
    "equipment": "설비_일괄등록_양식.csv",
    "parts": "부품_일괄등록_양식.csv",
    "logs": "유지보수이력_일괄등록_양식.csv",
}

# 표준 양식의 예시 행 (1~2행: 엑셀에서 바로 열어 어떤 식으로 쓰는지 보여 준다)
IMPORT_TEMPLATE_ROWS = {
    "equipment": [
        ["SUB-01", "제1변전실", "변전실", "", "본관 지하 1층", "22.9 kV", "수전 1,000 kVA", "", "정상",
         "2026-11-20", "2027-02-20", "예시 행 — 실제 자료로 바꿔 주세요"],
        ["TR-01", "변압기 TR-01", "변압기", "SUB-01", "본관 지하 1층 변전실", "22.9 kV / 380·220 V", "1,000 kVA",
         "1차 25.2 A", "정상", "2026-11-20", "2027-02-20", "상위설비코드에 상위 설비의 설비코드(SUB-01) 입력"],
    ],
    "parts": [
        ["MCCB 3P 200A", "차단기", "정격 200A / 25kA / 3극", "MDP-1", 4, 3, 3, "자재실 A-1",
         "예시 행 — 연결설비코드에 설비코드 입력(공용이면 비움)"],
        ["누전차단기 ELCB 30A", "차단기", "30A / 30mA / 2극", "", 2, 1, 2, "자재실 A-2",
         "예시 행 — 공용 부품은 연결설비코드를 비워 둠"],
    ],
    "logs": [
        ["2026-12-15", "TR-01", "정기점검", "김민수", "변압기 외관 및 부싱 상태 점검. 이상 없음.", "", 0,
         "예시 행 — 작업일은 YYYY-MM-DD"],
        ["2026-12-10", "MDP-1", "부품교체", "이영진", "MDP-1 분기 회로 과부하계전기 교체.", "과부하계전기", 1,
         "예시 행 — 사용부품명은 등록된 부품명과 똑같이"],
    ],
}

# AI 변환 결과에 흔히 나오는 상태/작업구분 표현을 표준 값으로 자동 변환
STATUS_ALIASES = {
    "양호": "정상", "정상운전": "정상", "운전중": "정상", "ok": "정상", "normal": "정상",
    "점검": "점검필요", "이상": "점검필요", "주의": "점검필요", "확인필요": "점검필요", "점검요": "점검필요",
    "불량": "고장", "고장중": "고장", "수리필요": "고장", "수리중": "고장", "error": "고장",
    "예비": "대기", "휴지": "대기", "미사용": "대기", "정지": "대기",
}

WORK_TYPE_ALIASES = {
    "점검": "정기점검", "일상점검": "정기점검", "교체": "부품교체",
    "수리": "고장수리", "고장": "고장수리", "예방": "예방정비", "정비": "예방정비",
    "측정": "측정시험", "시험": "측정시험",
}

IMPORT_PREVIEW_LIMIT = 20

# ----------------------------------------------------------------------
#  보조 백업 / 편집 비밀번호 잠금
# ----------------------------------------------------------------------
BACKUP_FILE_RE = re.compile(r"^facility_backup_(\d{8}_\d{6})(?:_\d+)?\.db$")
BACKUP_LATEST_NAME = "facility_latest.db"
DEFAULT_BACKUP_KEEP = 30
DEFAULT_BACKUP_INTERVAL_MIN = 5.0

# 편집 비밀번호 잠금 (v1.1) — 잠금 해제 토큰은 서버 메모리에만 보관 (12시간 유효)
EDIT_TOKEN_TTL_SECONDS = 12 * 3600
AUTH_EXEMPT_PATHS = ("/api/auth/unlock", "/api/auth/lock")
EDIT_LOCKED_MESSAGE = "편집 잠금이 켜져 있습니다. 비밀번호를 입력해 주세요."

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 정적 파일 MIME 형식 (운영체제의 mimetypes 등록과 무관하게 일정하게 제공)
STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
