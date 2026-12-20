# -*- coding: utf-8 -*-
"""
⚡ 전기 설비 관리 시스템 v1.2 — app_server 패키지
--------------------------------------------------------------------
모듈 구성
  config.py    버전·경로·기본 설비 분류·상태·작업 구분·CSV 양식 등 상수
  common.py    ApiError, 날짜/숫자/문자열 파싱, 분류 목록 검증, LAN IP, CSV 바이트
  db.py        Database(SQLite WAL·스키마·샘플) + FacilityStore(설비/부품/이력/분류/대시보드)
  auth.py      편집 비밀번호 해시(SHA-256+salt) + 해제 토큰 관리
  backup.py    settings.json 영속화(분류 목록 포함) + 2차 드라이브 자동 보조 백업
  csv_io.py    UTF-8 BOM CSV 내보내기·표준 양식 + 2-pass CSV 일괄 가져오기
  handlers.py  ThreadingHTTPServer 라우팅·정적 파일 제공 + CLI 진입점(main)
"""

from .config import APP_NAME, APP_VERSION
from .db import Database, FacilityStore
from .auth import EditAuth
from .backup import BackupManager
from .handlers import FacilityHTTPServer, Handler, main

__version__ = APP_VERSION

__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "__version__",
    "Database",
    "FacilityStore",
    "EditAuth",
    "BackupManager",
    "FacilityHTTPServer",
    "Handler",
    "main",
]
