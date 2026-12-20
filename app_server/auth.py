# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — 편집 비밀번호 잠금 / 해제 토큰 관리
--------------------------------------------------------------------
- hash_edit_password(): SHA-256 + salt (비밀번호 원문은 어디에도 저장하지 않는다)
- EditAuth: 잠금 확인 + 메모리 토큰 발급 (서버 재시작 시 모든 토큰 소멸)
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

from .config import EDIT_TOKEN_TTL_SECONDS


def hash_edit_password(password, salt):
    """SHA-256 + salt (비밀번호 원문은 어디에도 저장하지 않는다)."""
    return hashlib.sha256((str(salt) + ":" + str(password)).encode("utf-8")).hexdigest()


class EditAuth:
    """편집 잠금 확인 + 메모리 토큰 발급 (서버 재시작 시 모든 토큰 소멸).

    - 비밀번호 해시·소금(salt)은 data/settings.json 에만 저장한다.
    - 잠금이 꺼져 있으면(해시가 비어 있으면) 모든 요청을 그대로 허용한다.
    - 잠금이 켜져 있으면 편집(POST/PUT/DELETE)에만 X-Edit-Token 헤더를 요구한다.
      GET(조회·내보내기·양식 다운로드)은 토큰 없이 항상 열려 있다.
    """

    def __init__(self, backup_manager):
        self.mgr = backup_manager
        self.lock = threading.RLock()
        self.tokens = {}

    def enabled(self):
        return self.mgr.edit_lock_enabled()

    def verify_password(self, password):
        with self.mgr.lock:
            expected = (self.mgr.settings.get("edit_password_hash") or "").strip()
            salt = self.mgr.settings.get("edit_password_salt") or ""
        if not expected:
            return True
        if not isinstance(password, str) or password == "":
            return False
        actual = hash_edit_password(password, salt)
        return hmac.compare_digest(expected, actual)

    def issue_token(self):
        token = secrets.token_urlsafe(24)
        now = time.time()
        with self.lock:
            self._prune_locked(now)
            self.tokens[token] = now + EDIT_TOKEN_TTL_SECONDS
        return token

    def verify_token(self, token):
        if not token:
            return False
        now = time.time()
        with self.lock:
            exp = self.tokens.get(token)
            if exp is None:
                return False
            if exp < now:
                self.tokens.pop(token, None)
                return False
            return True

    def revoke(self, token):
        if not token:
            return
        with self.lock:
            self.tokens.pop(token, None)

    def revoke_all(self):
        with self.lock:
            self.tokens.clear()

    def _prune_locked(self, now):
        expired = [t for t, exp in self.tokens.items() if exp < now]
        for t in expired:
            self.tokens.pop(t, None)
