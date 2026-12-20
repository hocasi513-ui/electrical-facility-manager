# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — SQLite 데이터베이스 + 설비/부품/이력 저장소
--------------------------------------------------------------------
- Database: WAL 연결, 스키마 생성, 최초 실행 샘플 데이터, 백업 스냅샷
- FacilityStore: 설비(계층 구조)·부품(재고 조정)·유지보수 이력(재고 원자적 차감) CRUD,
  대시보드 집계, 샘플 데이터 관리, 설비 분류(카테고리) 조회/변경,
  CSV 일괄 가져오기/내보내기(csv_io 모듈로 위임)
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from datetime import date, timedelta

from . import csv_io
from .common import (
    ApiError,
    clean_str,
    default_equipment_fields,
    equipment_fields_info,
    now_str,
    part_is_low,
    parse_bool,
    parse_date,
    parse_int,
    sanitize_equipment_fields,
    today_str,
    validate_category_list,
    validate_equipment_fields,
)
from .config import (
    APP_NAME,
    APP_VERSION,
    DEFAULT_CATEGORIES,
    EQUIPMENT_CATEGORIES,  # v1.1 호환 별칭
    EQUIPMENT_STATUSES,
    PROTECTED_CATEGORIES,
    UPCOMING_DAYS,
    WORK_TYPES,
)

# ======================================================================
#  샘플 데이터 (최초 실행 시 1회 자동 입력)
#  키, 이름, 코드, 구분, 상위키, 위치, 전압, 용량, 정격전류, 상태, 최근점검(일), 차기점검(일), 비고
# ======================================================================

SAMPLE_EQUIPMENT = [
    ("e1", "제1변전실", "SUB-01", "변전실", None, "본관 지하 1층", "22.9 kV", "수전 1,000 kVA", "", "정상", -30, 45,
     "한국전력 22.9kV 인입 수전실. TR-01·TR-02 병렬 운용"),
    ("e2", "변압기 TR-01", "TR-01", "변압기", "e1", "본관 지하 1층 변전실", "22.9 kV / 380·220 V", "1,000 kVA", "1차 25.2 A", "정상", -30, 45,
     "몰드 변압기(2021년 설치). 절연저항 양호"),
    ("e3", "변압기 TR-02", "TR-02", "변압기", "e1", "본관 지하 1층 변전실", "22.9 kV / 380·220 V", "1,000 kVA", "1차 25.2 A", "대기", -30, 45,
     "예비 변압기. 월 1회 무부하 시운전"),
    ("e4", "메인판넬 MDP-1", "MDP-1", "메인판넬", "e1", "본관 지하 1층 전기실", "380/220 V", "800 kVA", "1,200 A", "정상", -25, 4,
     "제1변전실 주 배전반. 디지털계측기·SPD 설치"),
    ("e5", "서브판넬 SDP-1A", "SDP-1A", "서브판넬", "e4", "본관 1층 사무실 EPS", "380/220 V", "250 kVA", "225 A", "정상", -10, 50,
     "사무동 조명·콘센트·OA 전원"),
    ("e6", "서브판넬 SDP-1B", "SDP-1B", "서브판넬", "e4", "본관 2층 생산동", "380/220 V", "250 kVA", "225 A", "점검필요", -35, -5,
     "메인 차단기 트립 이력. 노후 MCCB 50A 교체 필요"),
    ("e7", "메인판넬 MDP-2", "MDP-2", "메인판넬", "e1", "본관 지하 1층 전기실", "380/220 V", "600 kVA", "800 A", "정상", -18, 10,
     "공조·냉동기 전용 배전반"),
    ("e8", "제2변전실", "SUB-02", "변전실", None, "별관 1층", "22.9 kV", "수전 500 kVA", "", "정상", -20, 60,
     "별관 수전실"),
    ("e9", "변압기 TR-03", "TR-03", "변압기", "e8", "별관 1층 변전실", "22.9 kV / 380·220 V", "500 kVA", "1차 12.6 A", "정상", -20, 30,
     "별관 전용 변압기"),
    ("e10", "메인판넬 MDP-3", "MDP-3", "메인판넬", "e8", "별관 1층 전기실", "380/220 V", "400 kVA", "600 A", "정상", -15, 40,
     "별관 메인 배전반"),
    ("e11", "서브판넬 SDP-2A", "SDP-2A", "서브판넬", "e10", "별관 야외 주차장", "380/220 V", "100 kVA", "100 A", "정상", -40, -3,
     "야외 조명·주차장 전원. 점검 기한 경과"),
    ("e12", "자가발전기 제어반", "GEN-01", "발전기", "e8", "별관 지상 발전기실", "380/220 V", "300 kVA (비상)", "450 A", "대기", -30, 25,
     "정전 시 자동 기동. 월 1회 시운전"),
]

#  키, 이름, 구분, 규격, 연결설비키, 설치, 재고, 최소재고, 위치, 비고
SAMPLE_PARTS = [
    ("p1", "MCCB 3P 200A", "차단기", "정격 200A / 25kA / 3극", "e4", 4, 2, 3, "자재실 A-1", "MDP-1 주 차단기 및 분기용"),
    ("p2", "MCCB 3P 100A", "차단기", "정격 100A / 25kA / 3극", "e5", 2, 3, 2, "자재실 A-1", ""),
    ("p3", "MCCB 3P 50A", "차단기", "정격 50A / 18kA / 3극", "e6", 4, 0, 2, "자재실 A-2", "SDP-1B 노후 차단기 교체용 — 추가 구매 필요"),
    ("p4", "전자접촉기 MC 32A", "접촉기", "코일 220V / 32A / 3극", "e4", 2, 4, 2, "자재실 B-1", ""),
    ("p5", "과부하계전기", "계전기", "정격 22~32A / 전자식", "e4", 2, 1, 2, "자재실 B-1", "MDP-1 분기 회로 보호"),
    ("p6", "퓨즈 30A", "퓨즈", "500V 30A / gG", "e5", 6, 20, 10, "자재실 B-2", ""),
    ("p7", "퓨즈 100A", "퓨즈", "500V 100A / gG", "e7", 3, 6, 6, "자재실 B-2", ""),
    ("p8", "고압 전력퓨즈 22.9kV", "퓨즈", "22.9kV 5A / PF", "e2", 3, 3, 2, "자재실 C-1", "TR-01 1차측 보호"),
    ("p9", "디지털계측기", "계측기", "전압·전류·전력·역률 / RS-485", "e4", 1, 1, 0, "자재실 C-2", "예비 1대 보유"),
    ("p10", "누전차단기 ELCB 30A", "차단기", "30A / 30mA / 2극", "e5", 2, 1, 2, "자재실 A-2", "사무실 EPS 습기 회로용"),
    ("p11", "서지보호장치 SPD", "보호장치", "3상 4선 / 40kA", "e4", 1, 2, 1, "자재실 C-2", ""),
    ("p12", "LED 표시등", "표시등", "220V 녹색·적색 / 22mm", None, 0, 12, 5, "자재실 D-1", "공용 소모품"),
    ("p13", "전선 CV 2.5㎟", "전선", "2.5㎟ 적색·흑색", None, 0, 3, 2, "자재실 D-2", "롤(100m) 단위 재고"),
    ("p14", "절연테이프", "소모품", "19mm × 20m 흑색", None, 0, 8, 5, "자재실 D-1", ""),
]

#  작업일(일), 설비키, 작업구분, 작업자, 작업내용, 부품키, 사용수량, 비고
SAMPLE_LOGS = [
    (-35, "e6", "정기점검", "박철호", "2층 생산동 분전반 정기점검. 분기 차단기 동작 상태 및 단자 조임 확인.", None, 0, ""),
    (-30, "e2", "정기점검", "김민수", "TR-01 외관 청소 및 부싱 상태 확인. 이상 없음.", None, 0, ""),
    (-25, "e4", "측정시험", "이영진", "MDP-1 절연저항 측정(500V): 120MΩ 이상 확인. 접지저항 3.8Ω.", None, 0, "정기 측정 결과 기록"),
    (-20, "e9", "정기점검", "박철호", "별관 TR-03 정기점검. 온도 상승 및 소음 이상 없음.", None, 0, ""),
    (-18, "e7", "정기점검", "김민수", "공조·냉동기 전용 배전반 점검. 100A 퓨즈 상태 양호.", None, 0, ""),
    (-12, "e11", "정기점검", "이영진", "야외 조명 분전반 점검. 우천 후 결로 흔적 확인, 방수 처리 보완 필요.", None, 0, ""),
    (-10, "e5", "정기점검", "김민수", "사무동 EPS 분전반 점검. 누전차단기 시험 버튼 정상 동작.", None, 0, ""),
    (-8, "e4", "부품교체", "이영진", "MDP-1 2번 분기 회로 과부하계전기 노후로 신품 교체. 교체 후 정상 동작 확인.", "p5", 1, ""),
    (-5, "e6", "고장수리", "김민수", "2층 생산동 분전반 메인 차단기 트립 발생. 부하 편중 및 차단기 노후 확인 — MCCB 50A 교체 필요, 재고 없음.", None, 0, "차단기 발주 필요"),
    (-2, "e4", "정기점검", "박철호", "MDP-1 월간 점검. 계측기 지시값 정상(380V/225A), 단자 발열 없음.", None, 0, ""),
]


# ======================================================================
#  데이터베이스
# ======================================================================

class Database:
    def __init__(self, path, seed=True):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA busy_timeout=8000")
            self._create_schema()
            if seed:
                self._seed_first_run()

    # ---- 트랜잭션 ----
    @contextmanager
    def tx(self):
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                try:
                    self.conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            else:
                self.conn.execute("COMMIT")

    def query_all(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def query_one(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchone()[0]

    # ---- 스키마 ----
    def _create_schema(self):
        with self.lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );

                CREATE TABLE IF NOT EXISTS equipment (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    code TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '기타',
                    parent_id INTEGER REFERENCES equipment(id) ON DELETE SET NULL,
                    location TEXT NOT NULL DEFAULT '',
                    voltage TEXT NOT NULL DEFAULT '',
                    capacity TEXT NOT NULL DEFAULT '',
                    current_rating TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '정상',
                    last_inspected TEXT NOT NULL DEFAULT '',
                    next_inspection TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    custom_fields TEXT NOT NULL DEFAULT '{}',
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS parts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    spec TEXT NOT NULL DEFAULT '',
                    equipment_id INTEGER REFERENCES equipment(id) ON DELETE SET NULL,
                    installed_qty INTEGER NOT NULL DEFAULT 0,
                    stock_qty INTEGER NOT NULL DEFAULT 0,
                    min_stock INTEGER NOT NULL DEFAULT 0,
                    location TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    equipment_id INTEGER REFERENCES equipment(id) ON DELETE SET NULL,
                    work_date TEXT NOT NULL,
                    work_type TEXT NOT NULL DEFAULT '정기점검',
                    worker TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    part_id INTEGER REFERENCES parts(id) ON DELETE SET NULL,
                    part_qty_used INTEGER NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_equipment_parent ON equipment(parent_id);
                CREATE INDEX IF NOT EXISTS idx_parts_equipment ON parts(equipment_id);
                CREATE INDEX IF NOT EXISTS idx_logs_equipment ON logs(equipment_id);
                CREATE INDEX IF NOT EXISTS idx_logs_work_date ON logs(work_date);
                """
            )
            # v1.3 — 기존 DB 마이그레이션: equipment.custom_fields 열이 없으면 추가한다
            cols = [r[1] for r in self.conn.execute("PRAGMA table_info(equipment)").fetchall()]
            if "custom_fields" not in cols:
                self.conn.execute("ALTER TABLE equipment ADD COLUMN custom_fields TEXT NOT NULL DEFAULT '{}'")

    def _seed_first_run(self):
        row = self.query_one("SELECT value FROM meta WHERE key='seeded'")
        if row is not None:
            return
        with self.tx() as c:
            row = c.execute("SELECT value FROM meta WHERE key='seeded'").fetchone()
            if row is not None:
                return
            self._insert_sample_rows(c)
            c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded', ?)", (now_str(),))

    def _insert_sample_rows(self, c):
        today = date.today()
        ts = now_str()

        def d(offset):
            return (today + timedelta(days=offset)).isoformat()

        eq_ids = {}
        for key, name, code, cat, pkey, loc, volt, cap, cur, status, loff, noff, notes in SAMPLE_EQUIPMENT:
            parent_id = eq_ids.get(pkey) if pkey else None
            cur_id = c.execute(
                """INSERT INTO equipment (name, code, category, parent_id, location, voltage, capacity,
                       current_rating, status, last_inspected, next_inspection, notes, is_sample, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                (name, code, cat, parent_id, loc, volt, cap, cur, status, d(loff), d(noff), notes, ts, ts),
            ).lastrowid
            eq_ids[key] = cur_id

        part_ids = {}
        for key, name, cat, spec, ekey, installed, stock, min_stock, loc, notes in SAMPLE_PARTS:
            eq_id = eq_ids.get(ekey) if ekey else None
            part_id = c.execute(
                """INSERT INTO parts (name, category, spec, equipment_id, installed_qty, stock_qty, min_stock,
                       location, notes, is_sample, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,1,?,?)""",
                (name, cat, spec, eq_id, installed, stock, min_stock, loc, notes, ts, ts),
            ).lastrowid
            part_ids[key] = part_id

        for loff, ekey, wtype, worker, desc, pkey, qty, notes in SAMPLE_LOGS:
            c.execute(
                """INSERT INTO logs (equipment_id, work_date, work_type, worker, description, part_id,
                       part_qty_used, notes, is_sample, created_at)
                   VALUES (?,?,?,?,?,?,?,?,1,?)""",
                (eq_ids.get(ekey), d(loff), wtype, worker, desc, part_ids.get(pkey) if pkey else None, qty, notes, ts),
            )

    # ---- 백업 ----
    def backup_to(self, dest_path):
        """sqlite3.Connection.backup() 로 일관된 스냅샷 복사."""
        with self.lock:
            dest = sqlite3.connect(dest_path)
            try:
                self.conn.backup(dest)
            finally:
                dest.close()

    def backup_bytes(self):
        fd, tmp = tempfile.mkstemp(prefix="efm-db-", suffix=".db")
        os.close(fd)
        try:
            self.backup_to(tmp)
            with open(tmp, "rb") as f:
                return f.read()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def close(self):
        with self.lock:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass


# ======================================================================
#  비즈니스 로직 (설비 · 부품 · 이력 · 분류 · 대시보드 · 샘플 · CSV)
# ======================================================================

class FacilityStore:
    def __init__(self, db):
        self.db = db
        self.backup_manager = None  # main() 에서 연결

    def _notify_change(self):
        if self.backup_manager is not None:
            self.backup_manager.request_backup()

    # ------------------------------------------------------------------
    #  설비 항목(필드) 설정 — v1.3 No-Code 동적 항목
    # ------------------------------------------------------------------
    def current_equipment_fields(self):
        mgr = self.backup_manager
        if mgr is not None:
            return mgr.equipment_fields()
        return default_equipment_fields()

    def fields_info(self):
        return equipment_fields_info(self.current_equipment_fields())

    def update_fields(self, data):
        """PUT /api/fields — 항목 설정 갱신. 삭제된 사용자 항목의 값은 설비에서도 정리한다."""
        mgr = self.backup_manager
        if mgr is None:
            raise ApiError(500, "설정 관리자가 연결되어 있지 않습니다.")
        before = sanitize_equipment_fields(self.current_equipment_fields())
        new_cfg = validate_equipment_fields(data, current=before)
        removed_keys = [c["key"] for c in before["custom"]
                        if c["key"] not in {n["key"] for n in new_cfg["custom"]}]
        mgr.set_equipment_fields(new_cfg)
        if removed_keys:
            removed_set = set(removed_keys)
            with self.db.tx() as c:
                rows = c.execute("SELECT id, custom_fields FROM equipment").fetchall()
                for r in rows:
                    cf = self._parse_custom_fields(r["custom_fields"])
                    if any(k in cf for k in removed_set):
                        cf = {k: v for k, v in cf.items() if k not in removed_set}
                        c.execute("UPDATE equipment SET custom_fields=?, updated_at=? WHERE id=?",
                                  (json.dumps(cf, ensure_ascii=False), now_str(), r["id"]))
        self._notify_change()
        info = self.fields_info()
        info["changed"] = True
        return info

    @staticmethod
    def _parse_custom_fields(raw):
        if isinstance(raw, dict):
            return {str(k): v for k, v in raw.items() if v is not None and str(v).strip() != ""}
        if isinstance(raw, (bytes, bytearray)):
            try:
                raw = bytes(raw).decode("utf-8")
            except UnicodeDecodeError:
                return {}
        if not isinstance(raw, str) or not raw.strip():
            return {}
        try:
            obj = json.loads(raw)
        except ValueError:
            return {}
        if not isinstance(obj, dict):
            return {}
        return {str(k): v for k, v in obj.items() if v is not None and str(v).strip() != ""}

    # ------------------------------------------------------------------
    #  설비 분류(카테고리) — v1.2 사용자 확장형
    # ------------------------------------------------------------------
    def current_categories(self):
        mgr = self.backup_manager
        if mgr is not None:
            return mgr.categories()
        return list(DEFAULT_CATEGORIES)

    def _category_usage(self):
        rows = self.db.query_all(
            "SELECT category, COUNT(*) AS cnt FROM equipment WHERE category IS NOT NULL AND category <> '' GROUP BY category ORDER BY category"
        )
        return {r["category"]: int(r["cnt"]) for r in rows}

    def categories_info(self):
        cats = self.current_categories()
        usage_all = self._category_usage()
        return {
            "ok": True,
            "categories": cats,
            "default_categories": list(DEFAULT_CATEGORIES),
            "custom_categories": [c for c in cats if c not in DEFAULT_CATEGORIES],
            "protected": list(PROTECTED_CATEGORIES),
            "usage": {c: usage_all.get(c, 0) for c in cats},
            "other_in_use": {c: n for c, n in usage_all.items() if c not in cats},
        }

    def update_categories(self, data):
        """PUT /api/categories — {categories: [...]} 전체 목록으로 교체."""
        if not isinstance(data, dict) or "categories" not in data:
            raise ApiError(400, "요청 본문에 categories 배열이 필요합니다. (예: {\"categories\": [\"변전실\", \"발전기\", ...]})")
        mgr = self.backup_manager
        if mgr is None:
            raise ApiError(500, "설정 관리자가 연결되어 있지 않습니다.")
        current = mgr.categories()
        new_list = validate_category_list(data.get("categories"), current=current, usage=self._category_usage())
        mgr.set_categories(new_list)
        info = self.categories_info()
        info["changed"] = True
        return info

    # ------------------------------------------------------------------
    #  설비
    # ------------------------------------------------------------------
    def _equipment_row(self, eid):
        row = self.db.query_one(
            "SELECT e.*, p.name AS parent_name FROM equipment e LEFT JOIN equipment p ON p.id=e.parent_id WHERE e.id=?",
            (eid,),
        )
        if row is None:
            raise ApiError(404, "설비를 찾을 수 없습니다. (ID %s)" % eid)
        return row

    @classmethod
    def _equipment_dict(cls, row):
        d = dict(row)
        d["is_sample"] = bool(d.get("is_sample"))
        d["custom_fields"] = cls._parse_custom_fields(d.get("custom_fields"))
        return d

    def list_equipment(self, q="", category="", status="", parent_id=None):
        sql = "SELECT e.*, p.name AS parent_name FROM equipment e LEFT JOIN equipment p ON p.id=e.parent_id"
        where, params = [], []
        if q:
            like = "%" + q + "%"
            where.append("(e.name LIKE ? OR e.code LIKE ? OR e.category LIKE ? OR e.location LIKE ? OR e.notes LIKE ? OR e.voltage LIKE ? OR e.capacity LIKE ? OR e.status LIKE ? OR e.custom_fields LIKE ?)")
            params.extend([like] * 9)
        if category:
            where.append("e.category = ?")
            params.append(category)
        if status:
            where.append("e.status = ?")
            params.append(status)
        if parent_id == "null":
            where.append("e.parent_id IS NULL")
        elif parent_id not in (None, ""):
            where.append("e.parent_id = ?")
            params.append(parse_int(parent_id, "상위 설비 ID"))
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY e.id"
        return [self._equipment_dict(r) for r in self.db.query_all(sql, params)]

    def get_equipment(self, eid):
        return self._equipment_dict(self._equipment_row(eid))

    def get_equipment_detail(self, eid):
        eq = self.get_equipment(eid)
        eq["parts"] = self.list_parts(equipment_id=eid)
        eq["logs"] = self.list_logs(equipment_id=eid)
        return eq

    def _descendant_ids(self, eid):
        rows = self.db.query_all("SELECT id, parent_id FROM equipment")
        children = {}
        for r in rows:
            children.setdefault(r["parent_id"], []).append(r["id"])
        out, stack = set(), list(children.get(eid, []))
        while stack:
            x = stack.pop()
            if x in out:
                continue
            out.add(x)
            stack.extend(children.get(x, []))
        return out

    def _validate_equipment(self, data, existing=None):
        base = {
            "name": existing["name"] if existing is not None else "",
            "code": existing["code"] if existing is not None else "",
            "category": existing["category"] if existing is not None else "기타",
            "parent_id": existing["parent_id"] if existing is not None else None,
            "location": existing["location"] if existing is not None else "",
            "voltage": existing["voltage"] if existing is not None else "",
            "capacity": existing["capacity"] if existing is not None else "",
            "current_rating": existing["current_rating"] if existing is not None else "",
            "status": existing["status"] if existing is not None else "정상",
            "last_inspected": existing["last_inspected"] if existing is not None else "",
            "next_inspection": existing["next_inspection"] if existing is not None else "",
            "notes": existing["notes"] if existing is not None else "",
        }
        for k in base:
            if k in data:
                base[k] = data[k]

        # v1.3 — 사용자 항목(custom_fields) dict: 기존 값에 병합, 빈 값은 키 제거
        if existing is not None:
            custom_fields = self._parse_custom_fields(existing["custom_fields"])
        else:
            custom_fields = {}
        if "custom_fields" in data:
            raw_cf = data.get("custom_fields")
            if raw_cf is None:
                raw_cf = {}
            if not isinstance(raw_cf, dict):
                raise ApiError(400, "custom_fields는 JSON 객체여야 합니다. (예: {\"cf_ab12\": \"한국전기\"})")
            for k, v in raw_cf.items():
                key = str(k).strip()
                if not key or len(key) > 64 or not all(ch.isalnum() or ch == "_" for ch in key):
                    raise ApiError(400, "사용자 항목 키가 올바르지 않습니다: %s" % key)
                if v is None or (isinstance(v, str) and v.strip() == ""):
                    custom_fields.pop(key, None)
                else:
                    custom_fields[key] = clean_str(v, 500)

        name = clean_str(base["name"], 120)
        if not name:
            raise ApiError(400, "설비명을 입력하세요.")
        status = clean_str(base["status"], 20) or "정상"
        if status not in EQUIPMENT_STATUSES:
            raise ApiError(400, "상태는 %s 중 하나여야 합니다." % " / ".join(EQUIPMENT_STATUSES))

        parent_raw = base["parent_id"]
        if parent_raw in (None, "", "0", 0):
            parent_id = None
        else:
            parent_id = parse_int(parent_raw, "상위 설비")
            if parent_id is not None and self.db.query_one("SELECT id FROM equipment WHERE id=?", (parent_id,)) is None:
                raise ApiError(400, "선택한 상위 설비가 존재하지 않습니다.")

        return {
            "name": name,
            "code": clean_str(base["code"], 60),
            "category": clean_str(base["category"], 40) or "기타",
            "parent_id": parent_id,
            "location": clean_str(base["location"], 200),
            "voltage": clean_str(base["voltage"], 60),
            "capacity": clean_str(base["capacity"], 60),
            "current_rating": clean_str(base["current_rating"], 60),
            "status": status,
            "last_inspected": parse_date(base["last_inspected"], "최근 점검일"),
            "next_inspection": parse_date(base["next_inspection"], "차기 점검일"),
            "notes": clean_str(base["notes"], 2000),
            "custom_fields": custom_fields,
        }

    def create_equipment(self, data):
        vals = self._validate_equipment(data)
        ts = now_str()
        cf_json = json.dumps(vals["custom_fields"], ensure_ascii=False)
        with self.db.tx() as c:
            cur = c.execute(
                """INSERT INTO equipment (name, code, category, parent_id, location, voltage, capacity,
                       current_rating, status, last_inspected, next_inspection, notes, custom_fields,
                       is_sample, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)""",
                (vals["name"], vals["code"], vals["category"], vals["parent_id"], vals["location"], vals["voltage"],
                 vals["capacity"], vals["current_rating"], vals["status"], vals["last_inspected"],
                 vals["next_inspection"], vals["notes"], cf_json, ts, ts),
            )
            new_id = cur.lastrowid
        self._notify_change()
        return self.get_equipment(new_id)

    def update_equipment(self, eid, data):
        existing = self._equipment_row(eid)
        vals = self._validate_equipment(data, existing)
        if vals["parent_id"] is not None:
            if vals["parent_id"] == eid or vals["parent_id"] in self._descendant_ids(eid):
                raise ApiError(400, "상위 설비로 자기 자신이나 하위 설비를 선택할 수 없습니다.")
        cf_json = json.dumps(vals["custom_fields"], ensure_ascii=False)
        with self.db.tx() as c:
            c.execute(
                """UPDATE equipment SET name=?, code=?, category=?, parent_id=?, location=?, voltage=?, capacity=?,
                       current_rating=?, status=?, last_inspected=?, next_inspection=?, notes=?, custom_fields=?,
                       updated_at=? WHERE id=?""",
                (vals["name"], vals["code"], vals["category"], vals["parent_id"], vals["location"], vals["voltage"],
                 vals["capacity"], vals["current_rating"], vals["status"], vals["last_inspected"],
                 vals["next_inspection"], vals["notes"], cf_json, now_str(), eid),
            )
        self._notify_change()
        return self.get_equipment(eid)

    def delete_equipment(self, eid):
        row = self._equipment_row(eid)
        with self.db.tx() as c:
            cur = c.execute("UPDATE equipment SET parent_id=?, updated_at=? WHERE parent_id=?", (row["parent_id"], now_str(), eid))
            reparented = cur.rowcount
            c.execute("DELETE FROM equipment WHERE id=?", (eid,))
        self._notify_change()
        return {"deleted": True, "id": eid, "name": row["name"], "reparented_children": reparented}

    # ------------------------------------------------------------------
    #  부품
    # ------------------------------------------------------------------
    def _part_row(self, pid):
        row = self.db.query_one(
            "SELECT p.*, e.name AS equipment_name FROM parts p LEFT JOIN equipment e ON e.id=p.equipment_id WHERE p.id=?",
            (pid,),
        )
        if row is None:
            raise ApiError(404, "부품을 찾을 수 없습니다. (ID %s)" % pid)
        return row

    @staticmethod
    def _part_dict(row):
        d = dict(row)
        d["is_sample"] = bool(d.get("is_sample"))
        d["low"] = part_is_low(row)
        d["shortage"] = max(int(row["min_stock"] or 0) - int(row["stock_qty"] or 0), 0)
        return d

    def list_parts(self, q="", equipment_id=None, low_only=False):
        sql = "SELECT p.*, e.name AS equipment_name FROM parts p LEFT JOIN equipment e ON e.id=p.equipment_id"
        where, params = [], []
        if q:
            like = "%" + q + "%"
            where.append("(p.name LIKE ? OR p.category LIKE ? OR p.spec LIKE ? OR p.location LIKE ? OR p.notes LIKE ? OR e.name LIKE ?)")
            params.extend([like] * 6)
        if equipment_id not in (None, ""):
            where.append("p.equipment_id = ?")
            params.append(parse_int(equipment_id, "설비 ID"))
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY p.id"
        items = [self._part_dict(r) for r in self.db.query_all(sql, params)]
        if parse_bool(low_only):
            items = [p for p in items if p["low"]]
        return items

    def get_part(self, pid):
        return self._part_dict(self._part_row(pid))

    def _validate_part(self, data, existing=None):
        base = {
            "name": existing["name"] if existing is not None else "",
            "category": existing["category"] if existing is not None else "",
            "spec": existing["spec"] if existing is not None else "",
            "equipment_id": existing["equipment_id"] if existing is not None else None,
            "installed_qty": existing["installed_qty"] if existing is not None else 0,
            "stock_qty": existing["stock_qty"] if existing is not None else 0,
            "min_stock": existing["min_stock"] if existing is not None else 0,
            "location": existing["location"] if existing is not None else "",
            "notes": existing["notes"] if existing is not None else "",
        }
        for k in base:
            if k in data:
                base[k] = data[k]

        name = clean_str(base["name"], 120)
        if not name:
            raise ApiError(400, "부품명을 입력하세요.")

        eq_raw = base["equipment_id"]
        if eq_raw in (None, "", "0", 0):
            equipment_id = None
        else:
            equipment_id = parse_int(eq_raw, "연결 설비")
            if equipment_id is not None and self.db.query_one("SELECT id FROM equipment WHERE id=?", (equipment_id,)) is None:
                raise ApiError(400, "선택한 연결 설비가 존재하지 않습니다.")

        return {
            "name": name,
            "category": clean_str(base["category"], 40),
            "spec": clean_str(base["spec"], 200),
            "equipment_id": equipment_id,
            "installed_qty": parse_int(base["installed_qty"], "설치 수량", default=0, minimum=0, maximum=1_000_000),
            "stock_qty": parse_int(base["stock_qty"], "재고 수량", default=0, minimum=0, maximum=1_000_000),
            "min_stock": parse_int(base["min_stock"], "최소 재고", default=0, minimum=0, maximum=1_000_000),
            "location": clean_str(base["location"], 120),
            "notes": clean_str(base["notes"], 2000),
        }

    def create_part(self, data):
        vals = self._validate_part(data)
        ts = now_str()
        with self.db.tx() as c:
            cur = c.execute(
                """INSERT INTO parts (name, category, spec, equipment_id, installed_qty, stock_qty, min_stock,
                       location, notes, is_sample, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,0,?,?)""",
                (vals["name"], vals["category"], vals["spec"], vals["equipment_id"], vals["installed_qty"],
                 vals["stock_qty"], vals["min_stock"], vals["location"], vals["notes"], ts, ts),
            )
            new_id = cur.lastrowid
        self._notify_change()
        return self.get_part(new_id)

    def update_part(self, pid, data):
        existing = self._part_row(pid)
        vals = self._validate_part(data, existing)
        with self.db.tx() as c:
            c.execute(
                """UPDATE parts SET name=?, category=?, spec=?, equipment_id=?, installed_qty=?, stock_qty=?,
                       min_stock=?, location=?, notes=?, updated_at=? WHERE id=?""",
                (vals["name"], vals["category"], vals["spec"], vals["equipment_id"], vals["installed_qty"],
                 vals["stock_qty"], vals["min_stock"], vals["location"], vals["notes"], now_str(), pid),
            )
        self._notify_change()
        return self.get_part(pid)

    def delete_part(self, pid):
        row = self._part_row(pid)
        with self.db.tx() as c:
            c.execute("DELETE FROM parts WHERE id=?", (pid,))
        self._notify_change()
        return {"deleted": True, "id": pid, "name": row["name"]}

    def adjust_part(self, pid, data):
        delta = parse_int(data.get("delta"), "변경 수량", default=0, allow_none=False)
        if delta == 0:
            raise ApiError(400, "변경 수량을 입력하세요. (양수=입고, 음수=출고)")
        if abs(delta) > 1_000_000:
            raise ApiError(400, "변경 수량이 너무 큽니다.")
        with self.db.tx() as c:
            row = c.execute("SELECT id, name, stock_qty FROM parts WHERE id=?", (pid,)).fetchone()
            if row is None:
                raise ApiError(404, "부품을 찾을 수 없습니다. (ID %s)" % pid)
            new_stock = int(row["stock_qty"]) + delta
            if new_stock < 0:
                raise ApiError(
                    409,
                    "재고가 부족합니다. 현재 재고 %d개에서 %d개를 출고할 수 없습니다." % (row["stock_qty"], abs(delta)),
                    {"stock_qty": int(row["stock_qty"])},
                )
            c.execute("UPDATE parts SET stock_qty=?, updated_at=? WHERE id=?", (new_stock, now_str(), pid))
        self._notify_change()
        return self.get_part(pid)

    # ------------------------------------------------------------------
    #  유지보수 이력
    # ------------------------------------------------------------------
    LOG_SELECT = (
        "SELECT l.*, e.name AS equipment_name, p.name AS part_name, p.spec AS part_spec "
        "FROM logs l LEFT JOIN equipment e ON e.id=l.equipment_id LEFT JOIN parts p ON p.id=l.part_id"
    )

    def _log_row(self, lid):
        row = self.db.query_one(self.LOG_SELECT + " WHERE l.id=?", (lid,))
        if row is None:
            raise ApiError(404, "유지보수 이력을 찾을 수 없습니다. (ID %s)" % lid)
        return row

    @staticmethod
    def _log_dict(row):
        d = dict(row)
        d["is_sample"] = bool(d.get("is_sample"))
        return d

    def list_logs(self, equipment_id=None, work_type="", q="", limit=None):
        sql = self.LOG_SELECT
        where, params = [], []
        if equipment_id not in (None, ""):
            where.append("l.equipment_id = ?")
            params.append(parse_int(equipment_id, "설비 ID"))
        if work_type:
            where.append("l.work_type = ?")
            params.append(work_type)
        if q:
            like = "%" + q + "%"
            where.append("(l.description LIKE ? OR l.worker LIKE ? OR l.notes LIKE ? OR l.work_type LIKE ? OR e.name LIKE ? OR p.name LIKE ?)")
            params.extend([like] * 6)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY l.work_date DESC, l.id DESC"
        if limit not in (None, ""):
            lim = parse_int(limit, "limit", default=100, minimum=1, maximum=2000)
            sql += " LIMIT ?"
            params.append(lim)
        return [self._log_dict(r) for r in self.db.query_all(sql, params)]

    def get_log(self, lid):
        return self._log_dict(self._log_row(lid))

    def create_log(self, data):
        eq_raw = data.get("equipment_id")
        if eq_raw in (None, "", "0", 0):
            equipment_id = None
        else:
            equipment_id = parse_int(eq_raw, "설비")
            if self.db.query_one("SELECT id FROM equipment WHERE id=?", (equipment_id,)) is None:
                raise ApiError(400, "선택한 설비가 존재하지 않습니다.")

        work_date = parse_date(data.get("work_date") or today_str(), "작업일", allow_empty=False)
        work_type = clean_str(data.get("work_type"), 30) or "정기점검"
        if work_type not in WORK_TYPES:
            raise ApiError(400, "작업 구분은 %s 중 하나여야 합니다." % " / ".join(WORK_TYPES))
        worker = clean_str(data.get("worker"), 60)
        description = clean_str(data.get("description"), 4000)
        if not description:
            raise ApiError(400, "작업 내용을 입력하세요.")
        notes = clean_str(data.get("notes"), 2000)

        part_raw = data.get("part_id")
        part_id = None if part_raw in (None, "", "0", 0) else parse_int(part_raw, "사용 부품")
        part_qty_used = parse_int(data.get("part_qty_used", 0), "사용 수량", default=0, minimum=0, maximum=1_000_000)
        deduct_stock = parse_bool(data.get("deduct_stock"), default=True)
        update_last = parse_bool(data.get("update_last_inspected"), default=False)

        if part_qty_used > 0 and part_id is None:
            raise ApiError(400, "사용한 부품을 먼저 선택하세요. (사용 수량 %d개)" % part_qty_used)
        if part_qty_used <= 0:
            part_id = None
            part_qty_used = 0
        if part_id is not None:
            row = self.db.query_one("SELECT id, name FROM parts WHERE id=?", (part_id,))
            if row is None:
                raise ApiError(400, "선택한 부품이 존재하지 않습니다.")

        ts = now_str()
        with self.db.tx() as c:
            stock_remaining = None
            if part_id is not None and deduct_stock and part_qty_used > 0:
                p = c.execute("SELECT id, name, stock_qty FROM parts WHERE id=?", (part_id,)).fetchone()
                if p is None:
                    raise ApiError(400, "선택한 부품이 존재하지 않습니다.")
                if int(p["stock_qty"]) < part_qty_used:
                    raise ApiError(
                        409,
                        "'%s' 재고가 부족합니다. (현재 %d개, 필요 %d개)" % (p["name"], p["stock_qty"], part_qty_used),
                        {"stock_qty": int(p["stock_qty"]), "part_name": p["name"]},
                    )
                cur = c.execute(
                    "UPDATE parts SET stock_qty = stock_qty - ?, updated_at=? WHERE id=? AND stock_qty >= ?",
                    (part_qty_used, ts, part_id, part_qty_used),
                )
                if cur.rowcount != 1:
                    raise ApiError(409, "재고 차감에 실패했습니다. 다시 시도해 주세요.")
                stock_remaining = int(p["stock_qty"]) - part_qty_used
            elif part_id is not None:
                p = c.execute("SELECT stock_qty FROM parts WHERE id=?", (part_id,)).fetchone()
                stock_remaining = int(p["stock_qty"]) if p else None

            cur = c.execute(
                """INSERT INTO logs (equipment_id, work_date, work_type, worker, description, part_id,
                       part_qty_used, notes, is_sample, created_at)
                   VALUES (?,?,?,?,?,?,?,?,0,?)""",
                (equipment_id, work_date, work_type, worker, description, part_id, part_qty_used, notes, ts),
            )
            log_id = cur.lastrowid

            if equipment_id is not None and update_last:
                e = c.execute("SELECT last_inspected FROM equipment WHERE id=?", (equipment_id,)).fetchone()
                if e is not None and (not e["last_inspected"] or work_date > e["last_inspected"]):
                    c.execute("UPDATE equipment SET last_inspected=?, updated_at=? WHERE id=?", (work_date, ts, equipment_id))

        self._notify_change()
        log = self.get_log(log_id)
        log["stock_remaining"] = stock_remaining
        log["stock_deducted"] = bool(part_id is not None and deduct_stock and part_qty_used > 0)
        return log

    def delete_log(self, lid):
        self._log_row(lid)
        with self.db.tx() as c:
            c.execute("DELETE FROM logs WHERE id=?", (lid,))
        self._notify_change()
        return {"deleted": True, "id": lid, "part_restored": False}

    # ------------------------------------------------------------------
    #  대시보드
    # ------------------------------------------------------------------
    def dashboard(self):
        today = date.today()
        today_s = today.isoformat()
        upcoming_to = (today + timedelta(days=UPCOMING_DAYS)).isoformat()

        eq_rows = self.db.query_all(
            "SELECT e.*, p.name AS parent_name FROM equipment e LEFT JOIN equipment p ON p.id=e.parent_id ORDER BY e.id"
        )
        # v1.3 — 차기 점검일 항목이 숨김(visible=false)이면 날짜 기준 경고를 집계하지 않는다
        fields_cfg = self.current_equipment_fields()
        next_visible = bool(((fields_cfg.get("builtin") or {}).get("next_inspection") or {}).get("visible", True))
        status_counts = {s: 0 for s in EQUIPMENT_STATUSES}
        alert_items, upcoming_items = [], []
        for r in eq_rows:
            e = self._equipment_dict(r)
            if e["status"] in status_counts:
                status_counts[e["status"]] += 1
            reasons = []
            abnormal = e["status"] in ("점검필요", "고장")
            if abnormal:
                reasons.append(e["status"])
            next_i = e["next_inspection"] if next_visible else ""
            if bool(next_i) and next_i <= today_s:
                if abnormal:
                    if next_i < today_s:
                        reasons.append("점검기한 경과")
                else:
                    reasons.append("점검기한 경과" if next_i < today_s else "점검기한 도래")
            if reasons:
                days = (date.fromisoformat(next_i) - today).days if next_i else None
                alert_items.append({
                    "id": e["id"], "name": e["name"], "code": e["code"], "category": e["category"],
                    "status": e["status"], "next_inspection": next_i, "days": days, "reasons": reasons,
                })
            elif bool(next_i) and today_s < next_i <= upcoming_to:
                upcoming_items.append({
                    "id": e["id"], "name": e["name"], "code": e["code"], "category": e["category"],
                    "status": e["status"], "next_inspection": next_i,
                    "days_left": (date.fromisoformat(next_i) - today).days,
                })

        parts_rows = self.db.query_all("SELECT * FROM parts ORDER BY id")
        low_items = []
        total_stock = 0
        for r in parts_rows:
            total_stock += int(r["stock_qty"] or 0)
            if part_is_low(r):
                low_items.append({
                    "id": r["id"], "name": r["name"], "spec": r["spec"], "stock_qty": int(r["stock_qty"]),
                    "min_stock": int(r["min_stock"]), "shortage": max(int(r["min_stock"]) - int(r["stock_qty"]), 0),
                    "location": r["location"],
                })
        low_items.sort(key=lambda p: (-p["shortage"], p["name"]))

        recent_from = (today - timedelta(days=30)).isoformat()
        logs_total = int(self.db.scalar("SELECT COUNT(*) FROM logs"))
        recent_30d = int(self.db.scalar("SELECT COUNT(*) FROM logs WHERE work_date >= ?", (recent_from,)))
        recent_logs = self.list_logs(limit=5)

        sample = self.db.query_one(
            """SELECT (SELECT COUNT(*) FROM equipment WHERE is_sample=1) AS equipment,
                      (SELECT COUNT(*) FROM parts WHERE is_sample=1) AS parts,
                      (SELECT COUNT(*) FROM logs WHERE is_sample=1) AS logs"""
        )
        totals = self.db.query_one(
            "SELECT (SELECT COUNT(*) FROM equipment) AS equipment, (SELECT COUNT(*) FROM parts) AS parts, (SELECT COUNT(*) FROM logs) AS logs"
        )

        return {
            "today": today_s,
            "total_equipment": len(eq_rows),
            "status_counts": status_counts,
            "alert": {
                "total": len(alert_items),
                "by_status": {"점검필요": status_counts["점검필요"], "고장": status_counts["고장"]},
                "overdue": len([a for a in alert_items if a["next_inspection"] and a["next_inspection"] < today_s]),
                "items": alert_items,
            },
            "upcoming": {"days": UPCOMING_DAYS, "total": len(upcoming_items), "items": upcoming_items},
            "total_parts": len(parts_rows),
            "total_stock_qty": total_stock,
            "low_stock": {"total": len(low_items), "items": low_items},
            "logs_total": logs_total,
            "recent_logs_30d": recent_30d,
            "recent_logs": recent_logs,
            "totals": {
                "equipment": int(totals["equipment"]),
                "parts": int(totals["parts"]),
                "logs": int(totals["logs"]),
            },
            "sample_counts": {
                "equipment": int(sample["equipment"]),
                "parts": int(sample["parts"]),
                "logs": int(sample["logs"]),
            },
        }

    # ------------------------------------------------------------------
    #  샘플 데이터 관리
    # ------------------------------------------------------------------
    def load_sample(self):
        with self.db.tx() as c:
            total = c.execute(
                "SELECT (SELECT COUNT(*) FROM equipment) + (SELECT COUNT(*) FROM parts) + (SELECT COUNT(*) FROM logs)"
            ).fetchone()[0]
            if total > 0:
                raise ApiError(409, "이미 등록된 자료가 있어 샘플 데이터를 넣을 수 없습니다. 먼저 자료를 비워 주세요.")
            self.db._insert_sample_rows(c)
        self._notify_change()
        return {"loaded": {"equipment": len(SAMPLE_EQUIPMENT), "parts": len(SAMPLE_PARTS), "logs": len(SAMPLE_LOGS)}}

    def clear_sample(self, data=None):
        data = data or {}
        delete_all = parse_bool(data.get("all"), default=False)
        with self.db.tx() as c:
            if delete_all:
                cnt_logs = c.execute("SELECT COUNT(*) FROM logs").fetchone()[0]
                cnt_parts = c.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
                cnt_eq = c.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
                c.execute("DELETE FROM logs")
                c.execute("DELETE FROM parts")
                c.execute("DELETE FROM equipment")
                try:
                    c.execute("DELETE FROM sqlite_sequence WHERE name IN ('equipment','parts','logs')")
                except sqlite3.Error:
                    pass
            else:
                eq_rows = c.execute("SELECT id, parent_id, is_sample FROM equipment").fetchall()
                info = {r["id"]: r for r in eq_rows}

                def resolve_parent(pid):
                    seen = set()
                    while pid is not None and pid in info and info[pid]["is_sample"] and pid not in seen:
                        seen.add(pid)
                        pid = info[pid]["parent_id"]
                    return pid

                cnt_logs = c.execute("SELECT COUNT(*) FROM logs WHERE is_sample=1").fetchone()[0]
                cnt_parts = c.execute("SELECT COUNT(*) FROM parts WHERE is_sample=1").fetchone()[0]
                c.execute("DELETE FROM logs WHERE is_sample=1")
                c.execute("DELETE FROM parts WHERE is_sample=1")
                for r in eq_rows:
                    if not r["is_sample"]:
                        new_parent = resolve_parent(r["parent_id"]) if r["parent_id"] is not None else None
                        if new_parent != r["parent_id"]:
                            c.execute("UPDATE equipment SET parent_id=?, updated_at=? WHERE id=?", (new_parent, now_str(), r["id"]))
                cnt_eq = c.execute("SELECT COUNT(*) FROM equipment WHERE is_sample=1").fetchone()[0]
                c.execute("DELETE FROM equipment WHERE is_sample=1")
        self._notify_change()
        return {"deleted": {"equipment": int(cnt_eq), "parts": int(cnt_parts), "logs": int(cnt_logs)}, "all": delete_all}

    # ------------------------------------------------------------------
    #  CSV 일괄 가져오기 / 내보내기 (csv_io 모듈)
    # ------------------------------------------------------------------
    def import_template(self, typ):
        return csv_io.import_template(typ, field_config=self.current_equipment_fields())

    def import_csv(self, data):
        return csv_io.run_import(self, data)

    def csv_payload(self, typ):
        return csv_io.export_payload(self.db, typ, self.LOG_SELECT, field_config=self.current_equipment_fields())

    def export_backup_json(self):
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "exported_at": now_str(),
            "categories": self.current_categories(),
            "equipment_fields": self.current_equipment_fields(),
            "equipment": [dict(r) for r in self.db.query_all("SELECT * FROM equipment ORDER BY id")],
            "parts": [dict(r) for r in self.db.query_all("SELECT * FROM parts ORDER BY id")],
            "logs": [dict(r) for r in self.db.query_all("SELECT * FROM logs ORDER BY id")],
        }
