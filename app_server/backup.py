# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — 설정 저장 + 자동 보조 백업 관리자
--------------------------------------------------------------------
- data/settings.json 영속화: 백업 폴더/보관 개수/주기/마지막 백업 결과,
  편집 비밀번호 해시·소금(salt), 설비 분류 목록(categories, v1.2)
- 설비 분류 목록 조회/추가/변경(categories, set_categories, add_categories)
- 자료 변경 시 설정된 2차 드라이브/공유 폴더로 sqlite3.Connection.backup()
  스냅샷 복사 (최근 N개 + facility_latest.db)
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sys
import threading
import time
from datetime import datetime

from .common import (
    ApiError,
    clean_str,
    default_equipment_fields,
    now_str,
    parse_bool,
    parse_float,
    parse_int,
    sanitize_categories,
    sanitize_equipment_fields,
    validate_category_list,
    validate_equipment_fields,
)
from .config import (
    BACKUP_FILE_RE,
    BACKUP_LATEST_NAME,
    DEFAULT_BACKUP_INTERVAL_MIN,
    DEFAULT_BACKUP_KEEP,
    DEFAULT_CATEGORIES,
)
from .auth import hash_edit_password


class BackupManager:
    """설정 파일 관리 + 2차 드라이브 자동 보조 백업.

    - request_backup(): 자료 변경 시 호출. 마지막 시도로부터 interval 이 지났으면 즉시,
      아니면 남은 시간 뒤에 한 번 더(최신 자료 반영) 백업한다.
    - backup_now(): '지금 백업' 버튼용 즉시 백업 (throttle 무시).
    """

    def __init__(self, db, settings_path):
        self.db = db
        self.settings_path = os.path.abspath(settings_path)
        self.lock = threading.RLock()
        self._cv = threading.Condition(self.lock)
        self._backup_lock = threading.Lock()
        self._pending = False
        self._stop = False
        self._last_attempt_mono = None
        self.settings = self._default_settings()
        self._load()
        self._thread = threading.Thread(target=self._worker, name="efm-backup-worker", daemon=True)
        self._thread.start()

    # ---- 설정 파일 ----
    @staticmethod
    def _default_settings():
        return {
            "backup_dir": "",
            "backup_keep": DEFAULT_BACKUP_KEEP,
            "backup_interval_minutes": DEFAULT_BACKUP_INTERVAL_MIN,
            "last_backup": None,
            "edit_password_salt": "",
            "edit_password_hash": "",
            "categories": list(DEFAULT_CATEGORIES),
            "equipment_fields": default_equipment_fields(),
        }

    def _load(self):
        try:
            with open(self.settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged = self._default_settings()
                for key in ("backup_dir", "backup_keep", "backup_interval_minutes", "last_backup",
                            "edit_password_salt", "edit_password_hash"):
                    if key in data:
                        merged[key] = data[key]
                if not isinstance(merged.get("last_backup"), dict):
                    merged["last_backup"] = None
                cats = sanitize_categories(data.get("categories"))
                merged["categories"] = cats if cats else list(DEFAULT_CATEGORIES)
                merged["equipment_fields"] = sanitize_equipment_fields(data.get("equipment_fields"))
                self.settings = merged
        except FileNotFoundError:
            self._save_locked()
        except (OSError, ValueError):
            self.settings = self._default_settings()

    def _save_locked(self):
        try:
            parent = os.path.dirname(self.settings_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = self.settings_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.settings_path)
        except OSError as e:
            sys.stdout.write("[경고] 설정 파일 저장 실패: %s (%s)\n" % (self.settings_path, e))

    # ---- 설비 분류 목록 (v1.2) ----
    def categories(self):
        with self.lock:
            cats = self.settings.get("categories")
            if not isinstance(cats, list) or not cats:
                cats = list(DEFAULT_CATEGORIES)
            return list(cats)

    def set_categories(self, new_list):
        """검증된 분류 목록으로 교체하고 설정 파일에 저장한다."""
        with self.lock:
            self.settings["categories"] = list(new_list)
            self._save_locked()
            return self.categories()

    def add_categories(self, names):
        """목록에 없는 분류 이름을 뒤에 추가한다. 실제로 추가된 이름 목록을 돌려준다."""
        with self.lock:
            cats = self.categories()
            added = []
            for raw in names or []:
                name = str(raw or "").strip()
                if name and name not in cats:
                    cats.append(name)
                    added.append(name)
            if added:
                self.settings["categories"] = cats
                self._save_locked()
            return added

    # ---- 설비 항목(필드) 설정 (v1.3) ----
    def equipment_fields(self):
        with self.lock:
            return sanitize_equipment_fields(self.settings.get("equipment_fields"))

    def set_equipment_fields(self, cfg):
        """검증된 항목 설정으로 교체하고 설정 파일에 저장한다."""
        with self.lock:
            self.settings["equipment_fields"] = sanitize_equipment_fields(cfg)
            self._save_locked()
            return self.equipment_fields()

    def _category_usage(self):
        try:
            rows = self.db.query_all(
                "SELECT category, COUNT(*) AS cnt FROM equipment WHERE category IS NOT NULL AND category <> '' GROUP BY category"
            )
            return {r["category"]: int(r["cnt"]) for r in rows}
        except Exception:
            return {}

    def public_settings(self):
        with self.lock:
            s = dict(self.settings)
            lb = s.get("last_backup")
            cats = self.categories()
            # 보안: 비밀번호 해시·소금(salt) 값은 절대로 응답에 포함하지 않는다
            return {
                "backup_dir": s.get("backup_dir") or "",
                "backup_keep": int(s.get("backup_keep") or DEFAULT_BACKUP_KEEP),
                "backup_interval_minutes": float(s.get("backup_interval_minutes") or DEFAULT_BACKUP_INTERVAL_MIN),
                "auto_backup_enabled": bool((s.get("backup_dir") or "").strip()),
                "last_backup": dict(lb) if isinstance(lb, dict) else None,
                "settings_path": self.settings_path,
                "edit_lock_enabled": bool((s.get("edit_password_hash") or "").strip()),
                "categories": cats,
                "custom_categories": [c for c in cats if c not in DEFAULT_CATEGORIES],
                "equipment_fields": self.equipment_fields(),
            }

    def edit_lock_enabled(self):
        with self.lock:
            return bool((self.settings.get("edit_password_hash") or "").strip())

    def update_settings(self, data):
        with self.lock:
            current = self.settings
            bdir = clean_str(data.get("backup_dir", current.get("backup_dir", "")), 500)
            if len(bdir) >= 2 and bdir[0] == bdir[-1] and bdir[0] in ('"', "'"):
                bdir = bdir[1:-1].strip()
            keep = parse_int(data.get("backup_keep", current.get("backup_keep", DEFAULT_BACKUP_KEEP)),
                             "보관 개수", default=DEFAULT_BACKUP_KEEP, minimum=1, maximum=365)
            interval = parse_float(data.get("backup_interval_minutes", current.get("backup_interval_minutes", DEFAULT_BACKUP_INTERVAL_MIN)),
                                   "백업 주기(분)", default=DEFAULT_BACKUP_INTERVAL_MIN, minimum=0.01, maximum=1440)

            if bdir:
                if len(bdir) < 2:
                    raise ApiError(400, "백업 폴더 경로가 올바르지 않습니다.")
                if os.path.exists(bdir) and not os.path.isdir(bdir):
                    raise ApiError(400, "백업 경로가 폴더가 아닙니다: %s" % bdir)
                try:
                    os.makedirs(bdir, exist_ok=True)
                    probe = os.path.join(bdir, ".efm_write_test")
                    with open(probe, "w", encoding="utf-8") as f:
                        f.write("ok")
                    os.remove(probe)
                except OSError as e:
                    raise ApiError(400, "백업 폴더에 쓸 수 없습니다: %s (%s)" % (bdir, e.strerror or e))

            # ---- 설비 분류 목록 (PUT /api/settings 로도 변경 가능) ----
            if "categories" in data:
                new_cats = validate_category_list(data.get("categories"), current=self.categories(),
                                                  usage=self._category_usage())
            else:
                new_cats = self.categories()

            # ---- 설비 항목(필드) 설정 (PUT /api/settings 로도 변경 가능, v1.3) ----
            if "equipment_fields" in data:
                new_fields = validate_equipment_fields(data.get("equipment_fields"), current=self.equipment_fields())
            else:
                new_fields = self.equipment_fields()

            # ---- 편집 비밀번호 잠금 (v1.1) ----
            new_salt = current.get("edit_password_salt") or ""
            new_hash = (current.get("edit_password_hash") or "").strip()
            if "edit_password" in data:
                pw = data.get("edit_password")
                if pw is None:
                    pw = ""
                if not isinstance(pw, str):
                    raise ApiError(400, "편집 비밀번호는 문자열이어야 합니다.")
                if pw != "":
                    if len(pw.strip()) < 4:
                        raise ApiError(400, "편집 비밀번호는 4자 이상으로 설정하세요.")
                    if len(pw) > 128:
                        raise ApiError(400, "편집 비밀번호는 128자 이하로 설정하세요.")
                    new_salt = secrets.token_hex(16)
                    new_hash = hash_edit_password(pw, new_salt)
                else:
                    new_salt = ""
                    new_hash = ""
            if "edit_lock_enabled" in data:
                want = parse_bool(data.get("edit_lock_enabled"), default=bool(new_hash))
                if want and not new_hash:
                    raise ApiError(400, "편집 잠금을 켜려면 편집 비밀번호(edit_password)를 함께 입력하세요.")
                if not want and new_hash:
                    new_salt = ""
                    new_hash = ""

            changed_dir = (bdir != (current.get("backup_dir") or "").strip())
            self.settings["backup_dir"] = bdir
            self.settings["backup_keep"] = keep
            self.settings["backup_interval_minutes"] = interval
            self.settings["edit_password_salt"] = new_salt
            self.settings["edit_password_hash"] = new_hash
            self.settings["categories"] = new_cats
            self.settings["equipment_fields"] = new_fields
            self._save_locked()
            if bdir and (changed_dir or self._last_attempt_mono is None):
                # 새 폴더가 설정되면 곧바로 첫 백업을 예약
                self._last_attempt_mono = None
                self._pending = True
                self._cv.notify_all()
        return self.public_settings()

    # ---- 백업 실행 ----
    def request_backup(self):
        with self._cv:
            if not (self.settings.get("backup_dir") or "").strip():
                return
            self._pending = True
            self._cv.notify_all()

    def _interval_seconds(self):
        try:
            minutes = float(self.settings.get("backup_interval_minutes") or DEFAULT_BACKUP_INTERVAL_MIN)
        except (TypeError, ValueError):
            minutes = DEFAULT_BACKUP_INTERVAL_MIN
        return max(minutes * 60.0, 0.05)

    def backup_now(self):
        """즉시 백업 (수동). 결과 dict 를 돌려준다."""
        with self.lock:
            bdir = (self.settings.get("backup_dir") or "").strip()
            if not bdir:
                raise ApiError(400, "백업 폴더가 설정되지 않았습니다. 먼저 백업 설정에서 폴더를 지정하세요.")
        with self._cv:
            self._pending = False
        result = self._perform_backup(bdir)
        return result

    def _perform_backup(self, bdir):
        with self._backup_lock:
            with self.lock:
                keep = int(self.settings.get("backup_keep") or DEFAULT_BACKUP_KEEP)
                self._last_attempt_mono = time.monotonic()
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            final_path = os.path.join(bdir, "facility_backup_%s.db" % stamp)
            if os.path.exists(final_path):
                stamp = stamp + "_%03d" % (int(time.time() * 1000) % 1000)
                final_path = os.path.join(bdir, "facility_backup_%s.db" % stamp)
            tmp_path = os.path.join(bdir, ".tmp_facility_backup_%s.db" % stamp)
            latest_path = os.path.join(bdir, BACKUP_LATEST_NAME)
            latest_tmp = os.path.join(bdir, ".tmp_facility_latest.db")
            try:
                os.makedirs(bdir, exist_ok=True)
                self.db.backup_to(tmp_path)
                os.replace(tmp_path, final_path)
                shutil.copyfile(final_path, latest_tmp)
                os.replace(latest_tmp, latest_path)
                kept = self._prune(bdir, keep, final_path)
                size = os.path.getsize(final_path)
                result = {
                    "time": now_str(),
                    "status": "ok",
                    "message": "백업 완료 (%s, 최근 %d개 보관)" % (os.path.basename(final_path), kept),
                    "file": final_path,
                    "latest_file": latest_path,
                    "dir": bdir,
                    "size": size,
                }
            except Exception as e:  # 드라이브 분리, 권한, 디스크 부족 등
                for p in (tmp_path, latest_tmp):
                    try:
                        if os.path.exists(p):
                            os.remove(p)
                    except OSError:
                        pass
                result = {
                    "time": now_str(),
                    "status": "error",
                    "message": "백업 실패: %s" % (getattr(e, "strerror", None) or e),
                    "file": "",
                    "latest_file": "",
                    "dir": bdir,
                    "size": 0,
                }
                sys.stdout.write("[백업 오류] %s\n" % result["message"])
            with self.lock:
                self.settings["last_backup"] = result
                self._save_locked()
            return result

    @staticmethod
    def _prune(bdir, keep, newest_path):
        """facility_backup_*.db 를 최신 keep 개만 남긴다."""
        try:
            names = [n for n in os.listdir(bdir) if BACKUP_FILE_RE.match(n)]
        except OSError:
            return 0
        names.sort(key=lambda n: (BACKUP_FILE_RE.match(n).group(1), n))
        if len(names) > keep:
            for old in names[: len(names) - keep]:
                old_path = os.path.join(bdir, old)
                if os.path.abspath(old_path) == os.path.abspath(newest_path):
                    continue
                try:
                    os.remove(old_path)
                except OSError:
                    pass
        try:
            return len([n for n in os.listdir(bdir) if BACKUP_FILE_RE.match(n)])
        except OSError:
            return min(len(names), keep)

    # ---- 백그라운드 작업자 ----
    def _worker(self):
        while True:
            with self._cv:
                while not self._stop:
                    bdir = (self.settings.get("backup_dir") or "").strip()
                    if not self._pending or not bdir:
                        self._cv.wait(timeout=5.0)
                        continue
                    interval = self._interval_seconds()
                    now = time.monotonic()
                    if self._last_attempt_mono is None:
                        due = now
                    else:
                        due = self._last_attempt_mono + interval
                    if now >= due:
                        self._pending = False
                        break
                    self._cv.wait(timeout=min(max(due - now, 0.05), 30.0))
                if self._stop:
                    return
            try:
                self._perform_backup(bdir)
            except Exception as e:
                sys.stdout.write("[백업 작업자 오류] %s\n" % e)

    def stop(self):
        with self._cv:
            self._stop = True
            self._cv.notify_all()
