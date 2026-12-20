#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
⚡ 전기 설비 관리 시스템 v1.2 — 실행 진입점 (얇은 런처)
--------------------------------------------------------------------
실제 서버 코드는 app_server/ 패키지에 모듈별로 나뉘어 있다.
  app_server/config.py   설정 상수 (버전 1.2.1, 기본 설비 분류, 경로 ...)
  app_server/common.py   공통 유틸리티 (ApiError, 파싱·검증, LAN IP ...)
  app_server/db.py       SQLite(WAL) 데이터베이스 + 설비/부품/이력/분류 저장소
  app_server/auth.py     편집 비밀번호 해시 + 해제 토큰
  app_server/backup.py   설정 저장(분류 목록 포함) + 2차 드라이브 자동 백업
  app_server/csv_io.py   CSV 내보내기·양식 + 2-pass CSV 일괄 가져오기
  app_server/handlers.py HTTP 라우팅·정적 파일 제공 + main()

실행:  python server.py [--port 8080] [--host 0.0.0.0] [--db data/facility.db]
                        [--settings data/settings.json] [--open] [--no-seed]
"""

import os
import sys

# 함께 들어 있는 Windows 포터블 Python(python\python312._pth)은 스크립트 폴더를
# sys.path 에 자동으로 넣지 않으므로, app_server 패키지를 찾을 수 있게 직접 추가한다.
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

from app_server import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
