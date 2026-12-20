#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — 서버 통합 테스트
--------------------------------------------------------------------
실행:  python3 tests/test_server.py -v
표준 라이브러리(unittest)만 사용하며, 테스트마다 임시 폴더에
DB·백업 설정·백업 파일을 새로 만들어 서버를 실제로 띄우고 검사한다.
(v1.1: CSV 일괄 가져오기·AI 변환 양식, 편집 비밀번호 잠금 테스트 포함)
(v1.2: app_server 모듈 분리, 정적 CSS/JS 모듈 제공·MIME·경로 이탈 차단,
       설비 분류 확장(/api/categories, CSV 자동 등록, 재시작 유지, 편집 잠금 보호),
       트리 모두 펼치기/접기 UI·HTML/JS DOM ID 교차 확인 포함)
"""

import csv
import http.client
import io
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_PY = os.path.join(BASE_DIR, "server.py")
BACKUP_RE = re.compile(r"^facility_backup_\d{8}_\d{6}(?:_\d+)?\.db$")


def pick_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def call(port, method, path, body=None, headers=None, expect_json=True, timeout=20):
    url = "http://127.0.0.1:%d%s" % (port, path)
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
            h = {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as e:
        raw = e.read()
        status = e.code
        h = {k.lower(): v for k, v in e.headers.items()}
    if not expect_json:
        return status, h, raw
    try:
        return status, h, json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return status, h, raw


def wait_until(fn, timeout=10.0, interval=0.08, msg="condition"):
    end = time.time() + timeout
    while time.time() < end:
        val = fn()
        if val:
            return val
        time.sleep(interval)
    raise AssertionError("timeout waiting for: " + msg)


def inspect_sqlite(path):
    """SQLite 파일의 무결성·테이블·행 수를 확인하고 dict 로 돌려준다."""
    with open(path, "rb") as f:
        header = f.read(16)
    con = sqlite3.connect(path)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {}
        for t in ("equipment", "parts", "logs"):
            if t in tables:
                counts[t] = con.execute("SELECT COUNT(*) FROM " + t).fetchone()[0]
        eq_names = [r[0] for r in con.execute("SELECT name FROM equipment")] if "equipment" in tables else []
    finally:
        con.close()
    return {"header": header, "integrity": integrity, "tables": tables, "counts": counts, "equipment_names": eq_names}


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="efm-test-")
        self.db_path = os.path.join(self.tmp, "data", "facility.db")
        self.settings_path = os.path.join(self.tmp, "data", "settings.json")
        self.log_path = os.path.join(self.tmp, "server.log")
        self.port = pick_port()
        self._log_fh = None
        self.proc = None
        self._start_server()

    # ---- 서버 수명주기 ----
    def _start_server(self):
        self._log_fh = open(self.log_path, "ab")
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, SERVER_PY, "--host", "127.0.0.1", "--port", str(self.port),
             "--db", self.db_path, "--settings", self.settings_path],
            stdout=self._log_fh, stderr=subprocess.STDOUT, env=env, cwd=self.tmp,
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("server exited early:\n" + self._server_log())
            try:
                st, _, data = call(self.port, "GET", "/api/ping", timeout=2)
                if st == 200 and isinstance(data, dict) and data.get("ok"):
                    return
            except Exception:
                pass
            time.sleep(0.08)
        raise RuntimeError("server did not start:\n" + self._server_log())

    def _stop_server(self):
        rc = None
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.send_signal(signal.SIGINT)
                try:
                    self.proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.proc.terminate()
                    try:
                        self.proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.proc.kill()
                        self.proc.wait(timeout=5)
            rc = self.proc.returncode
            self.proc = None
        if self._log_fh is not None:
            self._log_fh.close()
            self._log_fh = None
        return rc

    def _restart_server(self):
        rc = self._stop_server()
        self._start_server()
        return rc

    def _server_log(self):
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()[-5000:]
        except OSError:
            return ""

    def tearDown(self):
        rc = self._stop_server()
        shutil.rmtree(self.tmp, ignore_errors=True)
        if rc not in (0, -2, 2, None):
            sys.stderr.write("\n[teardown] unexpected exit code %r\n%s\n" % (rc, self._server_log()))

    # ---- 요청 도우미 ----
    def get(self, path, expect_json=True):
        return call(self.port, "GET", path, expect_json=expect_json)

    def post(self, path, body=None):
        return call(self.port, "POST", path, body if body is not None else {})

    def put(self, path, body):
        return call(self.port, "PUT", path, body)

    def delete(self, path):
        return call(self.port, "DELETE", path)

    def equip(self, name):
        st, _, items = self.get("/api/equipment")
        self.assertEqual(st, 200)
        for e in items:
            if e["name"] == name:
                return e
        self.fail("equipment not found: " + name)

    def part(self, name):
        st, _, items = self.get("/api/parts")
        self.assertEqual(st, 200)
        for p in items:
            if p["name"] == name:
                return p
        self.fail("part not found: " + name)

    def backup_files(self, d):
        if not os.path.isdir(d):
            return []
        return sorted(n for n in os.listdir(d) if BACKUP_RE.match(n))


CSS_JS_MODULES = [
    "/static/js/state.js", "/static/js/api.js", "/static/js/equipment.js", "/static/js/parts.js",
    "/static/js/logs.js", "/static/js/import_csv.js", "/static/js/settings_auth.js", "/static/js/app.js",
]


class TestStaticAndInfo(ServerTestCase):
    def test_index_and_server_info(self):
        st, h, raw = self.get("/", expect_json=False)
        self.assertEqual(st, 200)
        self.assertIn("text/html", h["content-type"])
        html = raw.decode("utf-8")
        self.assertIn("전기 설비 관리 시스템", html)
        self.assertIn("v1.3.0", html)
        # v1.2: index.html 은 화면 틀만 담고 CSS·JS 는 모듈 파일로 분리되어 있다
        self.assertIn('<link rel="stylesheet" href="/static/css/style.css">', html)
        for src in ("state.js", "api.js", "equipment.js", "parts.js", "logs.js", "import_csv.js", "settings_auth.js", "app.js"):
            self.assertIn('<script src="/static/js/%s"></script>' % src, html)
        self.assertNotIn("<style", html)
        self.assertNotIn("<script>", html)      # 인라인 스크립트 본문 없음
        self.assertIn("/api/export/csv?type=equipment", html)
        self.assertIn("일괄 가져오기 (AI·엑셀)", html)
        self.assertIn("설비 분류", html)
        self.assertIn("모두 펼치기", html)
        self.assertIn("모두 접기", html)
        self.assertIn("편집 허용", html)
        # v1.3 — 항목 설정 버튼 · 동적 트리 헤더
        self.assertIn("항목 설정", html)
        self.assertIn("fieldMgrBtn", html)
        self.assertIn("equipTableHead", html)

        st, _, raw2 = self.get("/static/index.html", expect_json=False)
        self.assertEqual(st, 200)
        self.assertEqual(raw, raw2)

        st, _, raw3 = self.get("/favicon.ico", expect_json=False)
        self.assertEqual(st, 200)

        st, _, info = self.get("/api/server-info")
        self.assertEqual(st, 200)
        self.assertEqual(info["version"], "1.3.0")
        self.assertEqual(info["port"], self.port)
        self.assertEqual(os.path.abspath(info["db_path"]), os.path.abspath(self.db_path))
        self.assertTrue(info["primary_url"].startswith("http://"))
        self.assertEqual(info["local_url"], "http://localhost:%d" % self.port)
        self.assertIsInstance(info["urls"], list)

    def test_css_and_js_modules_served_with_mime(self):
        # 표준 경로(/static/...) 와 짧은 별칭 경로(/css/..., /js/...) 모두 제공 + MIME 고정
        for p in ("/static/css/style.css", "/css/style.css"):
            st, h, raw = self.get(p, expect_json=False)
            self.assertEqual(st, 200, p)
            self.assertTrue(h["content-type"].startswith("text/css"), (p, h["content-type"]))
            self.assertIn(b":root", raw)
            self.assertNotIn(b"<style", raw)
        for p in ("/static/js/app.js", "/js/app.js", "/js/state.js"):
            st, h, raw = self.get(p, expect_json=False)
            self.assertEqual(st, 200, p)
            self.assertTrue(h["content-type"].startswith("application/javascript"), (p, h["content-type"]))
            self.assertNotIn(b"<script", raw)
        for p in CSS_JS_MODULES:
            st, h, raw = self.get(p, expect_json=False)
            self.assertEqual(st, 200, p)
            self.assertTrue(h["content-type"].startswith("application/javascript"), (p, h["content-type"]))
            self.assertGreater(len(raw), 500, p)
        st, _, _ = self.get("/static/js/does-not-exist.js", expect_json=False)
        self.assertEqual(st, 404)
        st, _, _ = self.get("/css/does-not-exist.css", expect_json=False)
        self.assertEqual(st, 404)

    def test_module_sources_keep_v1_features(self):
        # HTML 에서 JS 모듈로 옮겨간 v1.1 기능 문자열이 모듈 소스에 그대로 있는지 확인
        bundle = ""
        for p in CSS_JS_MODULES:
            st, _, raw = self.get(p, expect_json=False)
            self.assertEqual(st, 200, p)
            bundle += raw.decode("utf-8") + "\n"
        for needle in ("자동 보조 백업 설정", "지금 백업", "사내 AI(Gemini/Claude) 변환 프롬프트 복사",
                       "/api/import/template?type=", "편집 허용", "재고에서 차감", "모두 펼치기", "모두 접기",
                       "/api/categories", "설비 분류 관리", "설비 분류", "/api/equipment", "/api/logs", "/api/parts"):
            self.assertIn(needle, bundle, needle)
        st, _, css_raw = self.get("/static/css/style.css", expect_json=False)
        css = css_raw.decode("utf-8")
        for needle in (".topbar{", ".modal-overlay{", ".cat-item{", ".tree-toggle{", "--bg:#080e1c"):
            self.assertIn(needle, css, needle)

    def test_static_traversal_blocked(self):
        for p in ("/static/..%2fserver.py", "/static/%2e%2e/server.py", "/static/..\\server.py",
                  "/static/..%2fapp_server%2fdb.py", "/css/..%2f..%2fserver.py",
                  "/js/..%2f..%2fapp_server%2fconfig.py", "/static/js/..%2f..%2f..%2fserver.py",
                  "/js/%2e%2e/%2e%2e/app_server/handlers.py"):
            st, _, raw = self.get(p, expect_json=False)
            self.assertIn(st, (403, 404), p)
            self.assertNotIn(b"ThreadingHTTPServer", raw if isinstance(raw, bytes) else b"")
            self.assertNotIn(b"APP_VERSION", raw if isinstance(raw, bytes) else b"")

    def test_html_and_js_dom_ids_cross_check(self):
        st, _, html_raw = self.get("/", expect_json=False)
        self.assertEqual(st, 200)
        html = html_raw.decode("utf-8")
        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        js_srcs = re.findall(r'<script src="(/static/js/[^"]+)"></script>', html)
        self.assertEqual(js_srcs, CSS_JS_MODULES)
        js_all = ""
        for src in js_srcs:
            st, _, raw = self.get(src, expect_json=False)
            self.assertEqual(st, 200, src)
            js_all += raw.decode("utf-8") + "\n"
        # JS 템플릿 문자열이 동적으로 만드는 id 포함
        js_ids = set(re.findall(r'id="([A-Za-z0-9_\-]+)"', js_all))
        js_ids |= set(re.findall(r'id=\\"([A-Za-z0-9_\-]+)\\"', js_all))
        all_ids = html_ids | js_ids
        refs = set(re.findall(r"\$\(\s*['\"]#([A-Za-z0-9_\-]+)", js_all))
        self.assertGreater(len(refs), 30)
        missing = []
        for ref in sorted(refs):
            if ref in all_ids:
                continue
            # '#view-' + v 처럼 문자열을 이어 붙이는 선택자는 접두사로 확인
            if ref.endswith("-") and any(i.startswith(ref) for i in all_ids):
                continue
            missing.append(ref)
        self.assertEqual(missing, [])
        for need in ("globalSearch", "equipTableBody", "detailPanel", "partsTableBody", "logsTableBody",
                     "modalOverlay", "modalTitle", "modalBody", "fCat", "fStatus", "expandAllBtn",
                     "collapseAllBtn", "catMgrBtn", "exportBtn", "importBtn", "addEquipBtn", "backupBtn", "lockBtn"):
            self.assertIn(need, html_ids, need)


class TestSampleAndDashboard(ServerTestCase):
    def test_dashboard_seed_and_restart_persistence(self):
        st, _, d = self.get("/api/dashboard")
        self.assertEqual(st, 200)
        self.assertEqual(d["total_equipment"], 12)
        self.assertEqual(d["status_counts"], {"정상": 9, "점검필요": 1, "고장": 0, "대기": 2})
        self.assertEqual(d["alert"]["total"], 2)
        names = {a["name"] for a in d["alert"]["items"]}
        self.assertEqual(names, {"서브판넬 SDP-1B", "서브판넬 SDP-2A"})
        self.assertEqual(d["alert"]["overdue"], 2)
        self.assertEqual(d["upcoming"]["total"], 2)
        self.assertEqual(d["low_stock"]["total"], 5)
        low_names = {p["name"] for p in d["low_stock"]["items"]}
        self.assertIn("MCCB 3P 50A", low_names)
        self.assertEqual(d["total_parts"], 14)
        self.assertEqual(d["logs_total"], 10)
        self.assertEqual(d["recent_logs_30d"], 9)
        self.assertEqual(len(d["recent_logs"]), 5)
        self.assertGreaterEqual(d["recent_logs"][0]["work_date"], d["recent_logs"][1]["work_date"])
        self.assertEqual(d["sample_counts"], {"equipment": 12, "parts": 14, "logs": 10})

        st, _, eqs = self.get("/api/equipment")
        self.assertEqual(st, 200)
        self.assertEqual(len(eqs), 12)
        tr01 = [e for e in eqs if e["name"] == "변압기 TR-01"][0]
        self.assertEqual(tr01["parent_name"], "제1변전실")
        self.assertTrue(tr01["is_sample"])
        self.assertEqual(tr01["status"], "정상")

        mdp1 = self.equip("메인판넬 MDP-1")
        st, _, detail = self.get("/api/equipment/%d" % mdp1["id"])
        self.assertEqual(st, 200)
        self.assertEqual(len(detail["parts"]), 5)
        self.assertEqual(len(detail["logs"]), 3)

        st, _, low = self.get("/api/parts?low_stock=1")
        self.assertEqual(st, 200)
        self.assertEqual(len(low), 5)
        self.assertTrue(all(p["low"] for p in low))

        st, _, plogs = self.get("/api/logs?equipment_id=%d" % mdp1["id"])
        self.assertEqual(len(plogs), 3)
        st, _, lim = self.get("/api/logs?limit=2")
        self.assertEqual(len(lim), 2)

        # 재시작 후에도 자료 유지, 샘플 중복 입력 없음
        rc = self._restart_server()
        self.assertEqual(rc, 0)
        st, _, d2 = self.get("/api/dashboard")
        self.assertEqual(d2["total_equipment"], 12)
        self.assertEqual(d2["total_parts"], 14)
        self.assertEqual(d2["logs_total"], 10)

        # 잘못된 쿼리/없는 ID
        st, _, _ = self.get("/api/equipment/999999")
        self.assertEqual(st, 404)
        st, _, _ = self.get("/api/logs?limit=abc")
        self.assertEqual(st, 400)


class TestEquipmentCrud(ServerTestCase):
    def test_crud_tree_and_validation(self):
        st, _, root = self.post("/api/equipment", {"name": "테스트 변전실", "category": "변전실", "voltage": "22.9 kV"})
        self.assertEqual(st, 201)
        self.assertEqual(root["status"], "정상")
        self.assertIsNone(root["parent_id"])
        self.assertFalse(root["is_sample"])

        st, _, child = self.post("/api/equipment", {"name": "테스트 판넬", "code": "TP-01", "category": "메인판넬", "parent_id": root["id"], "status": "점검필요", "next_inspection": "2026-12-31"})
        self.assertEqual(st, 201)
        self.assertEqual(child["parent_id"], root["id"])
        self.assertEqual(child["parent_name"], "테스트 변전실")

        # 부분 수정
        st, _, upd = self.put("/api/equipment/%d" % child["id"], {"name": "테스트 판넬(수정)"})
        self.assertEqual(st, 200)
        self.assertEqual(upd["name"], "테스트 판넬(수정)")
        self.assertEqual(upd["code"], "TP-01")
        self.assertEqual(upd["status"], "점검필요")
        self.assertEqual(upd["next_inspection"], "2026-12-31")

        # 잘못된 입력
        st, _, err = self.post("/api/equipment", {"name": "  "})
        self.assertEqual(st, 400)
        st, _, err = self.post("/api/equipment", {"name": "X", "status": "이상한상태"})
        self.assertEqual(st, 400)
        self.assertIn("상태", err["error"])
        st, _, err = self.post("/api/equipment", {"name": "X", "next_inspection": "2026/01/01"})
        self.assertEqual(st, 400)
        st, _, err = self.post("/api/equipment", {"name": "X", "parent_id": 987654})
        self.assertEqual(st, 400)
        st, _, err = self.put("/api/equipment/%d" % root["id"], {"parent_id": root["id"]})
        self.assertEqual(st, 400)
        # 순환 참조 금지: root 의 상위로 child 선택 불가
        st, _, err = self.put("/api/equipment/%d" % root["id"], {"parent_id": child["id"]})
        self.assertEqual(st, 400)
        self.assertIn("하위 설비", err["error"])

        # 3단계: A > B > C 에서 B 삭제 → C 는 A 로 이동
        st, _, a = self.post("/api/equipment", {"name": "A설비"})
        st, _, b = self.post("/api/equipment", {"name": "B설비", "parent_id": a["id"]})
        st, _, c = self.post("/api/equipment", {"name": "C설비", "parent_id": b["id"]})
        st, _, delb = self.delete("/api/equipment/%d" % b["id"])
        self.assertEqual(st, 200)
        self.assertEqual(delb["reparented_children"], 1)
        st, _, cinfo = self.get("/api/equipment/%d" % c["id"])
        self.assertEqual(cinfo["parent_id"], a["id"])

        # 샘플 설비 삭제 시 이력은 남되 연결 해제
        sdp1b = self.equip("서브판넬 SDP-1B")
        st, _, dels = self.delete("/api/equipment/%d" % sdp1b["id"])
        self.assertEqual(st, 200)
        st, _, logs = self.get("/api/logs")
        self.assertEqual(len(logs), 10)
        orphan = [l for l in logs if "트립" in l["description"]]
        self.assertEqual(len(orphan), 1)
        self.assertIsNone(orphan[0]["equipment_id"])
        self.assertIsNone(orphan[0]["equipment_name"])

        st, _, _ = self.delete("/api/equipment/999999")
        self.assertEqual(st, 404)


class TestPartsCrud(ServerTestCase):
    def test_parts_crud_adjust_and_low_flag(self):
        mdp1 = self.equip("메인판넬 MDP-1")
        st, _, p = self.post("/api/parts", {"name": "테스트 차단기", "category": "차단기", "spec": "100A", "equipment_id": mdp1["id"], "stock_qty": 5, "min_stock": 2, "installed_qty": 1})
        self.assertEqual(st, 201)
        self.assertFalse(p["low"])
        self.assertEqual(p["shortage"], 0)
        self.assertEqual(p["equipment_name"], "메인판넬 MDP-1")

        st, _, p2 = self.put("/api/parts/%d" % p["id"], {"stock_qty": 1})
        self.assertEqual(st, 200)
        self.assertTrue(p2["low"])
        self.assertEqual(p2["shortage"], 1)
        self.assertEqual(p2["name"], "테스트 차단기")

        st, _, p3 = self.post("/api/parts/%d/adjust" % p["id"], {"delta": 4})
        self.assertEqual(st, 200)
        self.assertEqual(p3["stock_qty"], 5)
        self.assertFalse(p3["low"])

        st, _, p4 = self.post("/api/parts/%d/adjust" % p["id"], {"delta": -5})
        self.assertEqual(st, 200)
        self.assertEqual(p4["stock_qty"], 0)
        self.assertTrue(p4["low"])

        st, _, err = self.post("/api/parts/%d/adjust" % p["id"], {"delta": -1})
        self.assertEqual(st, 409)
        self.assertIn("재고가 부족", err["error"])
        self.assertEqual(self.part("테스트 차단기")["stock_qty"], 0)

        st, _, _ = self.post("/api/parts/%d/adjust" % p["id"], {"delta": 0})
        self.assertEqual(st, 400)
        st, _, _ = self.post("/api/parts/%d/adjust" % p["id"], {"delta": "abc"})
        self.assertEqual(st, 400)
        st, _, _ = self.put("/api/parts/%d" % p["id"], {"stock_qty": -3})
        self.assertEqual(st, 400)
        st, _, _ = self.post("/api/parts", {"name": "", "stock_qty": 1})
        self.assertEqual(st, 400)
        st, _, _ = self.post("/api/parts/%d/adjust" % 999999, {"delta": 1})
        self.assertEqual(st, 404)

        # 최소 재고 0 인 품목의 부족 판정: 재고 0 만 부족
        st, _, q0 = self.post("/api/parts", {"name": "최소0-재고0", "stock_qty": 0, "min_stock": 0})
        self.assertTrue(q0["low"])
        st, _, q1 = self.post("/api/parts", {"name": "최소0-재고1", "stock_qty": 1, "min_stock": 0})
        self.assertFalse(q1["low"])

        st, _, found = self.get("/api/parts?q=" + urllib.request.quote("테스트 차단기"))
        self.assertEqual(len(found), 1)

        st, _, delp = self.delete("/api/parts/%d" % p["id"])
        self.assertEqual(st, 200)
        st, _, _ = self.get("/api/parts/%d" % p["id"])
        self.assertEqual(st, 404)


class TestLogsAtomicStock(ServerTestCase):
    def test_log_creation_deducts_stock_atomically(self):
        sdp1a = self.equip("서브판넬 SDP-1A")
        st, _, part = self.post("/api/parts", {"name": "테스트 퓨즈", "stock_qty": 5, "min_stock": 1})
        self.assertEqual(st, 201)
        pid = part["id"]

        # 재고보다 많이 사용 → 409, 재고/이력 변화 없음
        st, _, err = self.post("/api/logs", {
            "equipment_id": sdp1a["id"], "work_date": "2026-12-20", "work_type": "부품교체", "worker": "테스터",
            "description": "퓨즈 6개 교체 시도", "part_id": pid, "part_qty_used": 6, "deduct_stock": True,
        })
        self.assertEqual(st, 409)
        self.assertIn("재고가 부족", err["error"])
        self.assertEqual(self.part("테스트 퓨즈")["stock_qty"], 5)
        self.assertEqual(self.get("/api/dashboard")[2]["logs_total"], 10)

        # 정상 차감
        st, _, log1 = self.post("/api/logs", {
            "equipment_id": sdp1a["id"], "work_date": "2026-12-20", "work_type": "부품교체", "worker": "테스터",
            "description": "퓨즈 2개 교체", "part_id": pid, "part_qty_used": 2, "deduct_stock": True,
        })
        self.assertEqual(st, 201)
        self.assertEqual(log1["part_name"], "테스트 퓨즈")
        self.assertEqual(log1["part_qty_used"], 2)
        self.assertEqual(log1["stock_remaining"], 3)
        self.assertTrue(log1["stock_deducted"])
        self.assertEqual(log1["equipment_name"], "서브판넬 SDP-1A")
        self.assertEqual(self.part("테스트 퓨즈")["stock_qty"], 3)

        # 차감 없이 기록
        st, _, log2 = self.post("/api/logs", {
            "equipment_id": sdp1a["id"], "work_date": "2026-12-19", "work_type": "정기점검", "worker": "테스터",
            "description": "차감 없이 참고 기록", "part_id": pid, "part_qty_used": 3, "deduct_stock": False,
        })
        self.assertEqual(st, 201)
        self.assertFalse(log2["stock_deducted"])
        self.assertEqual(self.part("테스트 퓨즈")["stock_qty"], 3)

        # 수량만 있고 부품 없음 → 400
        st, _, _ = self.post("/api/logs", {"description": "부품 누락", "part_qty_used": 1})
        self.assertEqual(st, 400)
        # 필수값/형식 오류
        st, _, _ = self.post("/api/logs", {"description": ""})
        self.assertEqual(st, 400)
        st, _, _ = self.post("/api/logs", {"description": "x", "work_type": "알수없음"})
        self.assertEqual(st, 400)
        st, _, _ = self.post("/api/logs", {"description": "x", "work_date": "2026-13-40"})
        self.assertEqual(st, 400)

        # 최근 점검일 자동 갱신
        before = self.equip("서브판넬 SDP-1A")["last_inspected"]
        st, _, log3 = self.post("/api/logs", {
            "equipment_id": sdp1a["id"], "work_date": "2030-01-02", "work_type": "정기점검", "worker": "테스터",
            "description": "최근 점검일 갱신 시험", "update_last_inspected": True,
        })
        self.assertEqual(st, 201)
        after = self.equip("서브판넬 SDP-1A")["last_inspected"]
        self.assertEqual(after, "2030-01-02")
        self.assertNotEqual(before, after)
        # update_last_inspected false 이면 변경 없음
        st, _, log4 = self.post("/api/logs", {
            "equipment_id": sdp1a["id"], "work_date": "2031-01-01", "work_type": "정기점검", "worker": "테스터",
            "description": "갱신 안 함", "update_last_inspected": False,
        })
        self.assertEqual(self.equip("서브판넬 SDP-1A")["last_inspected"], "2030-01-02")

        # 이력 삭제 (재고 자동 복원 없음)
        st, _, dell = self.delete("/api/logs/%d" % log1["id"])
        self.assertEqual(st, 200)
        self.assertFalse(dell["part_restored"])
        self.assertEqual(self.part("테스트 퓨즈")["stock_qty"], 3)

        # 설비 미지정 이력
        st, _, log5 = self.post("/api/logs", {"description": "공통 점검", "work_date": "2026-12-18", "work_type": "예방정비"})
        self.assertEqual(st, 201)
        self.assertIsNone(log5["equipment_id"])
        self.assertEqual(log5["part_id"], None)


class TestExports(ServerTestCase):
    def test_csv_exports_have_utf8_bom_and_korean_headers(self):
        expected = {"equipment": ("설비명", 12), "parts": ("부품명", 14), "logs": ("작업 구분", 10)}
        for typ, (col_name, row_count) in expected.items():
            st, h, raw = self.get("/api/export/csv?type=" + typ, expect_json=False)
            self.assertEqual(st, 200, typ)
            self.assertIn("text/csv", h["content-type"])
            self.assertIn("utf-8", h["content-type"].lower())
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM missing for " + typ)
            self.assertIn(b"\r\n", raw)
            self.assertIn("attachment", h.get("content-disposition", ""))
            self.assertIn("filename*=UTF-8''", h.get("content-disposition", ""))
            text = raw.decode("utf-8-sig")
            rows = list(csv.reader(io.StringIO(text)))
            self.assertEqual(rows[0][0], "번호")
            self.assertIn(col_name, rows[0])
            self.assertEqual(len(rows) - 1, row_count, typ)
        # 내용 확인
        st, _, raw = self.get("/api/export/csv?type=equipment", expect_json=False)
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        tr01 = [r for r in rows if len(r) > 1 and r[1] == "변압기 TR-01"][0]
        self.assertIn("제1변전실", tr01)
        rows = list(csv.reader(io.StringIO(self.get("/api/export/csv?type=parts", expect_json=False)[2].decode("utf-8-sig"))))
        mccb50 = [r for r in rows if len(r) > 1 and r[1] == "MCCB 3P 50A"][0]
        self.assertIn("부족", mccb50)

        st, _, err = self.get("/api/export/csv?type=unknown")
        self.assertEqual(st, 400)

    def test_backup_downloads(self):
        # DB 다운로드
        st, h, raw = self.get("/api/backup?format=db", expect_json=False)
        self.assertEqual(st, 200)
        self.assertTrue(raw.startswith(b"SQLite format 3\x00"), "not a SQLite file")
        self.assertIn("filename*=UTF-8''", h.get("content-disposition", ""))
        dl = os.path.join(self.tmp, "download.db")
        with open(dl, "wb") as f:
            f.write(raw)
        info = inspect_sqlite(dl)
        self.assertEqual(info["integrity"], "ok")
        self.assertEqual(info["counts"], {"equipment": 12, "parts": 14, "logs": 10})
        self.assertTrue({"equipment", "parts", "logs", "meta"}.issubset(info["tables"]))

        # JSON 다운로드
        st, h, raw = self.get("/api/backup?format=json", expect_json=False)
        self.assertEqual(st, 200)
        obj = json.loads(raw.decode("utf-8"))
        self.assertEqual(len(obj["equipment"]), 12)
        self.assertEqual(len(obj["parts"]), 14)
        self.assertEqual(len(obj["logs"]), 10)
        self.assertIn("exported_at", obj)

        st, _, _ = self.get("/api/backup?format=xml")
        self.assertEqual(st, 400)


class TestBackupSettingsAndFiles(ServerTestCase):
    def test_set_backup_dir_and_create_valid_sqlite_backup(self):
        # 초기 상태: 자동 백업 꺼짐
        st, _, s = self.get("/api/settings")
        self.assertEqual(st, 200)
        self.assertEqual(s["backup_dir"], "")
        self.assertFalse(s["auto_backup_enabled"])
        self.assertIsNone(s["last_backup"])
        self.assertEqual(s["backup_keep"], 30)
        self.assertAlmostEqual(s["backup_interval_minutes"], 5.0)

        # 폴더 미설정 상태에서 지금 백업 → 400
        st, _, err = self.post("/api/backup/now")
        self.assertEqual(st, 400)
        self.assertIn("백업 폴더", err["error"])

        # backup_dir 설정 (임시 폴더 — 실제로 없는 하위 폴더를 만들어 준다)
        bdir = os.path.join(self.tmp, "second_drive", "전기설비_백업")
        st, _, s2 = self.put("/api/settings", {"backup_dir": bdir, "backup_keep": 30, "backup_interval_minutes": 5})
        self.assertEqual(st, 200)
        self.assertEqual(s2["backup_dir"], bdir)
        self.assertTrue(s2["auto_backup_enabled"])
        self.assertTrue(os.path.isdir(bdir), "backup directory was not created")
        # 설정 파일이 실제로 저장됨
        self.assertTrue(os.path.isfile(self.settings_path))
        with open(self.settings_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["backup_dir"], bdir)

        # 설정 직후 첫 자동 백업이 실행된다
        wait_until(lambda: (self.get("/api/settings")[2]["last_backup"] or {}).get("status") == "ok", timeout=8, msg="first auto backup")
        files = self.backup_files(bdir)
        self.assertEqual(len(files), 1)
        self.assertIn("facility_latest.db", os.listdir(bdir))
        first_file = os.path.join(bdir, files[0])
        info = inspect_sqlite(first_file)
        self.assertEqual(info["header"], b"SQLite format 3\x00")
        self.assertEqual(info["integrity"], "ok")
        self.assertEqual(info["counts"], {"equipment": 12, "parts": 14, "logs": 10})
        latest_info = inspect_sqlite(os.path.join(bdir, "facility_latest.db"))
        self.assertEqual(latest_info["integrity"], "ok")
        self.assertEqual(latest_info["counts"], info["counts"])

        # 자료를 바꾼 뒤 '지금 백업' → 백업 파일에 변경 내용이 반영되어야 한다
        st, _, created = self.post("/api/equipment", {"name": "백업 검증 설비", "category": "기타"})
        self.assertEqual(st, 201)
        st, _, res = self.post("/api/backup/now")
        self.assertEqual(st, 200)
        self.assertTrue(res["ok"])
        lb = res["last_backup"]
        self.assertEqual(lb["status"], "ok")
        self.assertTrue(os.path.isfile(lb["file"]))
        self.assertTrue(BACKUP_RE.match(os.path.basename(lb["file"])))
        self.assertEqual(os.path.dirname(os.path.abspath(lb["file"])), os.path.abspath(bdir))
        self.assertGreater(lb["size"], 0)
        manual_info = inspect_sqlite(lb["file"])
        self.assertEqual(manual_info["integrity"], "ok")
        self.assertEqual(manual_info["counts"]["equipment"], 13)
        self.assertIn("백업 검증 설비", manual_info["equipment_names"])
        latest_info = inspect_sqlite(os.path.join(bdir, "facility_latest.db"))
        self.assertEqual(latest_info["counts"]["equipment"], 13)

        # GET /api/settings 에 마지막 백업 상태가 기록됨
        st, _, s3 = self.get("/api/settings")
        self.assertEqual(s3["last_backup"]["status"], "ok")
        self.assertEqual(s3["last_backup"]["file"], lb["file"])

        # 잘못된 백업 폴더는 거부
        plain_file = os.path.join(self.tmp, "plain.txt")
        with open(plain_file, "w", encoding="utf-8") as f:
            f.write("not a dir")
        st, _, err = self.put("/api/settings", {"backup_dir": plain_file})
        self.assertEqual(st, 400)
        self.assertIn("폴더", err["error"])
        st, _, err = self.put("/api/settings", {"backup_dir": os.path.join(plain_file, "sub")})
        self.assertEqual(st, 400)
        st, _, err = self.put("/api/settings", {"backup_dir": bdir, "backup_keep": 0})
        self.assertEqual(st, 400)
        st, _, err = self.put("/api/settings", {"backup_dir": bdir, "backup_interval_minutes": 0})
        self.assertEqual(st, 400)
        # 거부된 요청은 기존 설정을 바꾸지 않는다
        self.assertEqual(self.get("/api/settings")[2]["backup_dir"], bdir)

        # 비우면 자동 백업 꺼짐
        st, _, s4 = self.put("/api/settings", {"backup_dir": ""})
        self.assertEqual(st, 200)
        self.assertFalse(s4["auto_backup_enabled"])

        # 재시작해도 설정·마지막 백업 기록 유지
        self.assertEqual(self._restart_server(), 0)
        st, _, s5 = self.get("/api/settings")
        self.assertEqual(s5["backup_dir"], "")
        self.assertIsNotNone(s5["last_backup"])
        self.assertEqual(s5["last_backup"]["status"], "ok")

    def test_backup_prune_keeps_latest_n(self):
        bdir = os.path.join(self.tmp, "backup_prune")
        st, _, s = self.put("/api/settings", {"backup_dir": bdir, "backup_keep": 4, "backup_interval_minutes": 5})
        self.assertEqual(st, 200)
        wait_until(lambda: (self.get("/api/settings")[2]["last_backup"] or {}).get("status") == "ok", timeout=8, msg="initial auto backup")
        st, _, s = self.put("/api/settings", {"backup_keep": 2})
        self.assertEqual(st, 200)
        self.assertEqual(s["backup_keep"], 2)

        made = []
        for i in range(4):
            time.sleep(0.15 if i == 0 else 1.05)
            st, _, res = self.post("/api/backup/now")
            self.assertEqual(st, 200)
            made.append(os.path.basename(res["last_backup"]["file"]))
            files = self.backup_files(bdir)
            self.assertLessEqual(len(files), 2, "prune failed: %r" % files)

        files = self.backup_files(bdir)
        self.assertEqual(len(files), 2)
        # 가장 최근 두 개가 남는다
        self.assertEqual(files, sorted(made[-2:]))
        for n in files:
            info = inspect_sqlite(os.path.join(bdir, n))
            self.assertEqual(info["integrity"], "ok")
            self.assertEqual(info["counts"]["equipment"], 12)
        self.assertTrue(os.path.isfile(os.path.join(bdir, "facility_latest.db")))

    def test_auto_backup_on_mutation_throttled_and_manual_immediate(self):
        bdir = os.path.join(self.tmp, "backup_auto")
        # 시험을 빠르게 하기 위해 주기를 0.05분(3초)으로 설정 (API 는 소수 분 허용)
        st, _, s = self.put("/api/settings", {"backup_dir": bdir, "backup_keep": 30, "backup_interval_minutes": 0.05})
        self.assertEqual(st, 200)
        self.assertAlmostEqual(s["backup_interval_minutes"], 0.05, places=3)

        wait_until(lambda: (self.get("/api/settings")[2]["last_backup"] or {}).get("status") == "ok", timeout=8, msg="first auto backup")
        self.assertEqual(len(self.backup_files(bdir)), 1)
        t_first = time.time()

        # 변경 → 곧바로는 백업되지 않음(최소 간격 3초 제한)
        st, _, eq1 = self.post("/api/equipment", {"name": "자동백업 설비 1"})
        self.assertEqual(st, 201)
        time.sleep(1.0)
        self.assertEqual(len(self.backup_files(bdir)), 1, "throttle did not hold")

        # 간격이 지나면 밀린 백업이 실행되어 최신 변경이 반영된다
        wait_until(lambda: len(self.backup_files(bdir)) >= 2, timeout=8, msg="deferred auto backup")
        elapsed = time.time() - t_first
        self.assertGreaterEqual(elapsed, 2.5, "auto backup ran before throttle interval")
        newest = os.path.join(bdir, self.backup_files(bdir)[-1])
        info = inspect_sqlite(newest)
        self.assertEqual(info["integrity"], "ok")
        self.assertIn("자동백업 설비 1", info["equipment_names"])
        self.assertEqual(info["counts"]["equipment"], 13)

        # '지금 백업' 은 간격을 무시하고 즉시 실행
        st, _, eq2 = self.post("/api/equipment", {"name": "수동백업 설비 2"})
        self.assertEqual(st, 201)
        before_count = len(self.backup_files(bdir))
        st, _, res = self.post("/api/backup/now")
        self.assertEqual(st, 200)
        self.assertEqual(res["last_backup"]["status"], "ok")
        self.assertEqual(len(self.backup_files(bdir)), before_count + 1)
        info = inspect_sqlite(res["last_backup"]["file"])
        self.assertIn("수동백업 설비 2", info["equipment_names"])
        self.assertEqual(info["integrity"], "ok")

        # parts/logs 변경도 백업을 예약한다 (간격 짧게 다시 설정)
        time.sleep(0.2)
        count_now = len(self.backup_files(bdir))
        st, _, part = self.post("/api/parts", {"name": "자동백업 부품", "stock_qty": 3, "min_stock": 1})
        self.assertEqual(st, 201)
        st, _, log = self.post("/api/logs", {"equipment_id": eq1["id"], "work_type": "부품교체", "worker": "테스터", "description": "자동백업 시험", "part_id": part["id"], "part_qty_used": 1})
        self.assertEqual(st, 201)
        wait_until(lambda: len(self.backup_files(bdir)) > count_now, timeout=10, msg="auto backup after log mutation")
        newest = os.path.join(bdir, self.backup_files(bdir)[-1])
        con = sqlite3.connect(newest)
        try:
            stock = con.execute("SELECT stock_qty FROM parts WHERE name='자동백업 부품'").fetchone()[0]
            logs_n = con.execute("SELECT COUNT(*) FROM logs").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(stock, 2)
        self.assertEqual(logs_n, 11)

    def test_settings_update_without_backup_dir_keeps_manual_download(self):
        # 자동 백업을 쓰지 않아도 DB 백업 다운로드는 항상 가능
        st, _, raw = self.get("/api/backup?format=db", expect_json=False)
        self.assertEqual(st, 200)
        self.assertTrue(raw.startswith(b"SQLite format 3\x00"))


class TestConcurrency(ServerTestCase):
    def _run_threads(self, n, fn):
        barrier = threading.Barrier(n)
        results = [None] * n

        def runner(i):
            try:
                barrier.wait(timeout=10)
                results[i] = fn(i)
            except Exception as e:  # noqa
                results[i] = ("EXC", repr(e))

        threads = [threading.Thread(target=runner, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=40)
        self.assertTrue(all(not t.is_alive() for t in threads), "threads did not finish")
        return results

    def test_concurrent_stock_deduction_never_oversells(self):
        st, _, part = self.post("/api/parts", {"name": "동시성 부품", "stock_qty": 10, "min_stock": 1})
        self.assertEqual(st, 201)
        pid = part["id"]
        eq = self.equip("메인판넬 MDP-1")

        def worker(i):
            return self.post("/api/logs", {
                "equipment_id": eq["id"], "work_date": "2026-12-20", "work_type": "부품교체",
                "worker": "T%d" % i, "description": "동시 차감 %d" % i,
                "part_id": pid, "part_qty_used": 1, "deduct_stock": True,
            })

        results = self._run_threads(14, worker)
        statuses = sorted(r[0] if isinstance(r, tuple) and isinstance(r[0], int) else -1 for r in results)
        self.assertEqual(statuses.count(201), 10, results)
        self.assertEqual(statuses.count(409), 4, results)
        self.assertEqual(self.part("동시성 부품")["stock_qty"], 0)
        d = self.get("/api/dashboard")[2]
        self.assertEqual(d["logs_total"], 20)
        st, _, logs = self.get("/api/logs?q=" + urllib.request.quote("동시 차감"))
        self.assertEqual(len(logs), 10)

    def test_concurrent_creates_and_adjusts(self):
        eq = self.equip("메인판넬 MDP-1")

        def create_eq(i):
            return self.post("/api/equipment", {"name": "동시설비-%02d" % i, "parent_id": eq["id"]})

        res = self._run_threads(16, create_eq)
        self.assertTrue(all(isinstance(r, tuple) and r[0] == 201 for r in res), res)
        ids = {r[2]["id"] for r in res}
        self.assertEqual(len(ids), 16)
        self.assertEqual(self.get("/api/dashboard")[2]["total_equipment"], 28)

        st, _, part = self.post("/api/parts", {"name": "동시 입고 부품", "stock_qty": 0, "min_stock": 1})
        pid = part["id"]

        def inc(i):
            return self.post("/api/parts/%d/adjust" % pid, {"delta": 1})

        res = self._run_threads(20, inc)
        self.assertTrue(all(isinstance(r, tuple) and r[0] == 200 for r in res), res)
        self.assertEqual(self.part("동시 입고 부품")["stock_qty"], 20)

    def test_concurrent_reads_and_writes(self):
        errors = []
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                for path in ("/api/dashboard", "/api/equipment", "/api/parts", "/api/logs", "/api/settings"):
                    st, _, _ = self.get(path)
                    if st != 200:
                        errors.append((path, st))

        def writer(i):
            for k in range(5):
                st, _, e = self.post("/api/equipment", {"name": "혼합-%d-%d" % (i, k)})
                if st != 201:
                    errors.append(("create", st))
                    continue
                st, _, _ = self.put("/api/equipment/%d" % e["id"], {"status": "대기"})
                if st != 200:
                    errors.append(("update", st))
                if k % 2 == 0:
                    st, _, _ = self.delete("/api/equipment/%d" % e["id"])
                    if st != 200:
                        errors.append(("delete", st))

        readers = [threading.Thread(target=reader) for _ in range(3)]
        for t in readers:
            t.start()
        self._run_threads(5, lambda i: writer(i))
        stop.set()
        for t in readers:
            t.join(timeout=20)
        self.assertEqual(errors, [])
        st, _, d = self.get("/api/dashboard")
        # 각 스레드가 5개 중 k=0,2,4 (3개)를 삭제해 2개씩 남음 → 12 + 5×2 = 22
        self.assertEqual(d["total_equipment"], 12 + 5 * 2)


class TestSampleManagement(ServerTestCase):
    def test_clear_sample_keeps_user_data_and_reload(self):
        mdp1 = self.equip("메인판넬 MDP-1")
        sdp1b = self.equip("서브판넬 SDP-1B")
        # 사용자가 추가한 자료 (샘플 설비의 하위/연결 포함)
        st, _, ueq = self.post("/api/equipment", {"name": "사용자 판넬", "parent_id": mdp1["id"]})
        self.assertEqual(st, 201)
        st, _, upart = self.post("/api/parts", {"name": "사용자 부품", "equipment_id": sdp1b["id"], "stock_qty": 2, "min_stock": 1})
        self.assertEqual(st, 201)
        st, _, ulog = self.post("/api/logs", {"equipment_id": sdp1b["id"], "work_date": "2026-12-20", "work_type": "정기점검", "worker": "나", "description": "사용자 기록"})
        self.assertEqual(st, 201)

        st, _, res = self.post("/api/sample/clear", {"all": False})
        self.assertEqual(st, 200)
        self.assertEqual(res["deleted"], {"equipment": 12, "parts": 14, "logs": 10})
        st, _, d = self.get("/api/dashboard")
        self.assertEqual(d["totals"], {"equipment": 1, "parts": 1, "logs": 1})
        self.assertEqual(d["sample_counts"], {"equipment": 0, "parts": 0, "logs": 0})
        st, _, eqs = self.get("/api/equipment")
        self.assertEqual(eqs[0]["name"], "사용자 판넬")
        self.assertIsNone(eqs[0]["parent_id"])  # 샘플 상위(MDP-1 → 제1변전실 모두 샘플)가 사라져 최상위로
        st, _, ups = self.get("/api/parts")
        self.assertEqual(ups[0]["name"], "사용자 부품")
        self.assertIsNone(ups[0]["equipment_id"])
        st, _, uls = self.get("/api/logs")
        self.assertEqual(uls[0]["description"], "사용자 기록")
        self.assertIsNone(uls[0]["equipment_id"])

        # 두 번째 삭제는 0건
        st, _, res2 = self.post("/api/sample/clear", {"all": False})
        self.assertEqual(res2["deleted"], {"equipment": 0, "parts": 0, "logs": 0})

        # 사용자 자료가 남아 있으면 샘플 넣기 거부
        st, _, err = self.post("/api/sample/load")
        self.assertEqual(st, 409)

        # 전체 삭제
        st, _, res3 = self.post("/api/sample/clear", {"all": True})
        self.assertEqual(st, 200)
        self.assertEqual(res3["deleted"], {"equipment": 1, "parts": 1, "logs": 1})
        self.assertEqual(self.get("/api/dashboard")[2]["totals"], {"equipment": 0, "parts": 0, "logs": 0})

        # 샘플 다시 넣기
        st, _, ld = self.post("/api/sample/load")
        self.assertEqual(st, 200)
        self.assertEqual(ld["loaded"], {"equipment": 12, "parts": 14, "logs": 10})
        self.assertEqual(self.get("/api/dashboard")[2]["totals"], {"equipment": 12, "parts": 14, "logs": 10})
        st, _, err = self.post("/api/sample/load")
        self.assertEqual(st, 409)


class TestHttpDetails(ServerTestCase):
    def test_bad_json_unknown_routes_and_keepalive(self):
        st, _, err = call(self.port, "POST", "/api/equipment", body="{not json", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)
        self.assertIn("error", err)
        st, _, err = call(self.port, "POST", "/api/equipment", body="[1,2,3]", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)
        st, _, _ = self.get("/api/does-not-exist")
        self.assertEqual(st, 404)
        st, _, _ = self.put("/api/equipment/abc", {"name": "x"})
        self.assertEqual(st, 404)
        st, _, _ = self.delete("/api/parts/abc")
        self.assertEqual(st, 404)

        # HTTP/1.1 keep-alive: 본문이 있는 POST 뒤에도 같은 연결에서 다음 요청이 정상 처리
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            body = json.dumps({"name": "keepalive 설비"}, ensure_ascii=False).encode("utf-8")
            conn.request("POST", "/api/equipment", body=body, headers={"Content-Type": "application/json", "Content-Length": str(len(body))})
            r1 = conn.getresponse()
            r1.read()
            self.assertEqual(r1.status, 201)
            # 오류가 나는 POST(본문 소비 후 오류) 뒤 재연결 여부와 무관하게 서버는 살아 있어야 한다
            conn.request("GET", "/api/ping")
            r2 = conn.getresponse()
            r2.read()
            self.assertEqual(r2.status, 200)
            # 본문 없이 backup/now 호출(설정 없음 → 400) 후에도 서버 생존
            body = b"{}"
            conn.request("POST", "/api/backup/now", body=body, headers={"Content-Type": "application/json", "Content-Length": str(len(body))})
            r3 = conn.getresponse()
            r3.read()
            self.assertEqual(r3.status, 400)
        finally:
            conn.close()
        st, _, ping = self.get("/api/ping")
        self.assertEqual(st, 200)
        self.assertTrue(ping["ok"])
        self.assertEqual(ping["version"], "1.3.0")


# ======================================================================
#  v1.1 — CSV 일괄 가져오기 (AI 변환 틀)
# ======================================================================

EQ_HEADER = "설비코드,설비명,구분,상위설비코드,설치위치,전압,용량,정격전류,상태,최근점검일,차기점검일,비고"
PARTS_HEADER = "부품명,품목,규격,연결설비코드,장착수량,예비재고,최소재고,보관위치,비고"
LOGS_HEADER = "작업일,설비코드,작업구분,작업자,작업내용,사용부품명,사용수량,비고"


class ImportTestCase(ServerTestCase):
    def import_csv(self, typ, csv_text, mode="upsert", dry_run=True, token=None, extra=None):
        body = {"type": typ, "csv_text": csv_text, "mode": mode, "dry_run": dry_run}
        if extra:
            body.update(extra)
        headers = {"X-Edit-Token": token} if token else None
        return call(self.port, "POST", "/api/import/csv", body, headers=headers)

    def equip_by_code(self, code):
        st, _, items = self.get("/api/equipment")
        self.assertEqual(st, 200)
        for e in items:
            if e["code"] == code:
                return e
        return None

    def part_by_name(self, name, spec=None):
        st, _, items = self.get("/api/parts")
        self.assertEqual(st, 200)
        for p in items:
            if p["name"] == name and (spec is None or p["spec"] == spec):
                return p
        return None

    def totals(self):
        st, _, d = self.get("/api/dashboard")
        self.assertEqual(st, 200)
        return d["totals"]


class TestImportTemplate(ImportTestCase):
    def test_templates_have_utf8_bom_korean_headers_and_examples(self):
        expected = {
            "equipment": EQ_HEADER.split(","),
            "parts": PARTS_HEADER.split(","),
            "logs": LOGS_HEADER.split(","),
        }
        for typ, header in expected.items():
            st, h, raw = self.get("/api/import/template?type=" + typ, expect_json=False)
            self.assertEqual(st, 200, typ)
            self.assertIn("text/csv", h["content-type"])
            self.assertIn("utf-8", h["content-type"].lower())
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM missing for " + typ)
            self.assertIn(b"\r\n", raw)
            self.assertIn("attachment", h.get("content-disposition", ""))
            self.assertIn("filename*=UTF-8''", h.get("content-disposition", ""))
            rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
            self.assertEqual(rows[0], header, typ)
            self.assertIn(len(rows) - 1, (1, 2), typ)  # 예시 행 1~2개
            for r in rows[1:]:
                self.assertEqual(len(r), len(header), typ)
                self.assertTrue(r[1].strip(), typ)  # 설비명/부품명/작업내용 등
        # 설비 양식에는 상위설비코드로 계층을 보여 주는 예시가 포함된다
        st, _, raw = self.get("/api/import/template?type=equipment", expect_json=False)
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertTrue(any(r[3] for r in rows[1:]), "상위설비코드 예시가 없음")
        # 기본값은 equipment 양식
        st, h, raw2 = self.get("/api/import/template", expect_json=False)
        self.assertEqual(st, 200)
        self.assertEqual(raw2, raw)
        # 잘못된 타입
        st, _, err = self.get("/api/import/template?type=unknown")
        self.assertEqual(st, 400)
        self.assertIn("type", err["error"])


class TestImportEquipment(ImportTestCase):
    def test_two_pass_parent_resolution_child_before_parent_with_fence_and_bom(self):
        # 자식 행이 부모 행보다 먼저 나오고, 가장 상위(SUB-X)는 맨 마지막에 있다.
        # ```csv 코드블록 + 앞뒤 설명 문장 + BOM + CRLF + 따옴표 안 쉼표까지 섞어서 검사한다.
        csv_text = (
            "\ufeff자료를 변환했습니다:\r\n\r\n```csv\r\n"
            + EQ_HEADER + "\r\n"
            + 'SDP-X,신규 서브판넬,서브판넬,MDP-X,2층,380/220 V,"100 kVA",100 A,점검필요,2026.1.5,2026/07/01,"쉼표, 포함된 비고"\r\n'
            + "TR-X,신규 변압기,변압기,SUB-X,지하,22.9 kV,\"수전 1,000 kVA\",25.2 A,양호,2026-01-05,,알리아스 상태\r\n"
            + "MDP-X,신규 메인판넬,메인판넬,SUB-X,지하 1층 전기실,380/220 V,800 kVA,1200 A,정상,,, \r\n"
            + "SUB-X,신규 변전실,변전실,,지하 1층,22.9 kV,\"수전 1,000 kVA\",,정상,,,\r\n"
            + "TR-Y,기존 부모 연결 테스트,변압기,MDP-1,1층,,,,정상,,,\r\n"
            + "```\r\n\r\n위와 같이 정리했습니다."
        )
        st, _, prev = self.import_csv("equipment", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["dry_run"], True)
        self.assertEqual(prev["total_rows"], 5)
        self.assertEqual(prev["to_insert"], 5)
        self.assertEqual(prev["to_update"], 0)
        self.assertEqual(prev["to_skip"], 0)
        self.assertEqual(prev["error_count"], 0, prev["errors"])
        # 상태값 변환 경고 (양호 → 정상)
        self.assertTrue(any(w["row"] == 3 and "양호" in w["message"] for w in prev["warnings"]), prev["warnings"])
        self.assertEqual(len(prev["preview"]), 5)
        self.assertEqual(prev["preview"][0]["action"], "insert")
        self.assertEqual(prev["preview"][0]["row"], 2)
        # dry_run 은 DB 를 바꾸지 않는다
        self.assertEqual(self.totals(), {"equipment": 12, "parts": 14, "logs": 10})

        st, _, res = self.import_csv("equipment", csv_text, dry_run=False)
        self.assertEqual(st, 200, res)
        self.assertTrue(res["committed"])
        self.assertEqual(res["inserted"], 5)
        self.assertEqual(res["updated"], 0)
        self.assertEqual(res["skipped"], 0)
        self.assertEqual(res["error_count"], 0)
        self.assertEqual(res["message"], "신규 5건 · 수정 0건 · 건너뜀 0건 · 오류 0건")
        self.assertEqual(self.totals()["equipment"], 17)

        # 2-pass: 자식이 먼저 나와도 부모 code 로 parent_id 가 채워진다
        sub = self.equip_by_code("SUB-X")
        mdp = self.equip_by_code("MDP-X")
        sdp = self.equip_by_code("SDP-X")
        trx = self.equip_by_code("TR-X")
        try_ = self.equip_by_code("TR-Y")
        self.assertIsNotNone(sub); self.assertIsNotNone(mdp); self.assertIsNotNone(sdp)
        self.assertIsNone(sub["parent_id"])
        self.assertEqual(mdp["parent_id"], sub["id"])
        self.assertEqual(mdp["parent_name"], "신규 변전실")
        self.assertEqual(sdp["parent_id"], mdp["id"])
        self.assertEqual(sdp["parent_name"], "신규 메인판넬")
        self.assertEqual(trx["parent_id"], sub["id"])
        # 기존 DB 설비코드(MDP-1)도 부모로 해석된다
        mdp1 = self.equip_by_code("MDP-1")
        self.assertEqual(try_["parent_id"], mdp1["id"])
        self.assertEqual(try_["parent_name"], "메인판넬 MDP-1")

        # 값 검증: 날짜 정규화, 쉼표 포함 따옴표 값, 상태 별칭 변환
        self.assertEqual(sdp["last_inspected"], "2026-01-05")
        self.assertEqual(sdp["next_inspection"], "2026-07-01")
        self.assertEqual(sdp["capacity"], "100 kVA")
        self.assertEqual(sdp["notes"], "쉼표, 포함된 비고")
        self.assertEqual(sdp["status"], "점검필요")
        self.assertFalse(sdp["is_sample"])
        self.assertEqual(trx["status"], "정상")
        self.assertEqual(trx["capacity"], "수전 1,000 kVA")
        self.assertEqual(trx["current_rating"], "25.2 A")

        # 같은 파일을 다시 upsert 하면 전부 수정, skip 면 전부 건너뜀
        st, _, again = self.import_csv("equipment", csv_text, mode="upsert", dry_run=True)
        self.assertEqual(st, 200)
        self.assertEqual((again["to_insert"], again["to_update"], again["to_skip"], again["error_count"]), (0, 5, 0, 0))
        st, _, skipped = self.import_csv("equipment", csv_text, mode="skip", dry_run=False)
        self.assertEqual(st, 200)
        self.assertEqual((skipped["inserted"], skipped["updated"], skipped["skipped"]), (0, 0, 5))
        self.assertEqual(self.totals()["equipment"], 17)

    def test_upsert_updates_existing_code_and_keeps_empty_cells(self):
        before = self.equip_by_code("TR-01")
        self.assertTrue(before["is_sample"])
        orig_loc, orig_notes, orig_cat = before["location"], before["notes"], before["category"]
        csv_text = EQ_HEADER + "\n" + "TR-01,변압기 TR-01 개조,변압기,,,380/220 V,,,점검필요,2026-12-01,,\n"
        st, _, prev = self.import_csv("equipment", csv_text, mode="upsert", dry_run=True)
        self.assertEqual(st, 200)
        self.assertEqual((prev["to_insert"], prev["to_update"], prev["to_skip"], prev["error_count"]), (0, 1, 0, 0))
        self.assertEqual(self.equip_by_code("TR-01")["name"], before["name"])  # dry_run

        st, _, res = self.import_csv("equipment", csv_text, mode="upsert", dry_run=False)
        self.assertEqual(st, 200)
        self.assertEqual((res["inserted"], res["updated"], res["skipped"]), (0, 1, 0))
        after = self.equip_by_code("TR-01")
        self.assertEqual(after["id"], before["id"])
        self.assertEqual(after["name"], "변압기 TR-01 개조")
        self.assertEqual(after["voltage"], "380/220 V")            # 채운 칸은 반영
        self.assertEqual(after["status"], "점검필요")
        self.assertEqual(after["last_inspected"], "2026-12-01")
        self.assertEqual(after["location"], orig_loc)               # 빈 칸은 기존 값 유지
        self.assertEqual(after["notes"], orig_notes)
        self.assertEqual(after["category"], orig_cat)
        self.assertEqual(after["parent_id"], before["parent_id"])
        self.assertFalse(after["is_sample"])                         # 가져온 자료는 사용자 자료로 표시
        self.assertEqual(self.totals()["equipment"], 12)

        # skip 모드는 기존 설비를 건드리지 않는다
        csv2 = EQ_HEADER + "\nTR-01,건너뛰어야 함,변압기,,다른 위치,,,,\n"
        st, _, prev2 = self.import_csv("equipment", csv2, mode="skip", dry_run=True)
        self.assertEqual(st, 200)
        self.assertEqual((prev2["to_insert"], prev2["to_update"], prev2["to_skip"], prev2["error_count"]), (0, 0, 1, 0))
        st, _, res2 = self.import_csv("equipment", csv2, mode="skip", dry_run=False)
        self.assertEqual(st, 200)
        self.assertEqual((res2["inserted"], res2["updated"], res2["skipped"]), (0, 0, 1))
        still = self.equip_by_code("TR-01")
        self.assertEqual(still["name"], "변압기 TR-01 개조")
        self.assertEqual(still["location"], orig_loc)

    def test_duplicate_code_in_same_batch_later_row_wins(self):
        csv_text = EQ_HEADER + "\n" + "".join([
            "NEW-D,처음 이름,변압기,,1층,,,,정상,,,\n",
            "NEW-D,나중 이름,변압기,,2층,,,,정상,,,\n",
        ])
        st, _, prev = self.import_csv("equipment", csv_text, mode="upsert", dry_run=True)
        self.assertEqual(st, 200)
        self.assertEqual((prev["to_insert"], prev["to_update"], prev["error_count"]), (1, 1, 0))
        self.assertTrue(any("같은 설비코드" in w["message"] for w in prev["warnings"]))
        st, _, res = self.import_csv("equipment", csv_text, mode="upsert", dry_run=False)
        self.assertEqual(st, 200)
        self.assertEqual((res["inserted"], res["updated"]), (1, 1))
        self.assertEqual(self.equip_by_code("NEW-D")["name"], "나중 이름")
        self.assertEqual(self.equip_by_code("NEW-D")["location"], "2층")

    def test_row_validation_errors_and_warnings(self):
        csv_text = EQ_HEADER + "\n" + "".join([
            "OK-1,정상 설비,변압기,,,,,,이상한상태,,,알수없는 상태\n",       # 2: 상태 경고 → 정상
            "OK-2,알리아스 설비,임의구분,,,,,,양호,,,표준 아닌 구분 경고\n",    # 3: 구분/상태 경고
            "NO-NAME,,변압기,,,,,,정상,,,\n",                          # 4: 설비명 누락 오류
            "BAD-P,고아 설비,변압기,NO-PARENT,,,,,정상,,,\n",                # 5: 상위설비코드 없음 오류
            "BAD-D,날짜 오류 설비,변압기,,,,,,정상,2026-13-40,,\n",         # 6: 날짜 오류
            "SELF-1,자기 참조,변압기,SELF-1,,,,,정상,,,\n",              # 7: 자기 자신 상위
            "CYC-A,순환A,변압기,CYC-B,,,,,정상,,,\n",                    # 8: 순환
            "CYC-B,순환B,변압기,CYC-A,,,,,정상,,,\n",                    # 9: 순환
            "CHILD-BAD,오류 부모의 자식,변압기,BAD-P,,,,,정상,,,\n",      # 10: 부모 행이 오류 → 연쇄 오류
        ])
        st, _, prev = self.import_csv("equipment", csv_text, mode="upsert", dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["total_rows"], 9)
        self.assertEqual(prev["to_insert"], 2)
        self.assertEqual(prev["error_count"], 7)
        err_rows = sorted(e["row"] for e in prev["errors"])
        self.assertEqual(err_rows, [4, 5, 6, 7, 8, 9, 10])
        msgs = {e["row"]: e["message"] for e in prev["errors"]}
        self.assertIn("설비명", msgs[4])
        self.assertIn("NO-PARENT", msgs[5])
        self.assertIn("2026-13-40", msgs[6])
        self.assertIn("자기 자신", msgs[7])
        self.assertIn("순환", msgs[8])
        self.assertIn("순환", msgs[9])
        self.assertIn("BAD-P", msgs[10])
        warn_rows = sorted(w["row"] for w in prev["warnings"])
        self.assertIn(2, warn_rows)
        self.assertIn(3, warn_rows)
        self.assertEqual(self.totals()["equipment"], 12)  # dry_run 후에도 변화 없음
        # 오류 행에는 preview 항목도 error 로 표시
        err_items = [p for p in prev["preview"] if p["action"] == "error"]
        self.assertEqual(len(err_items), 7)

        st, _, res = self.import_csv("equipment", csv_text, mode="upsert", dry_run=False)
        self.assertEqual(st, 200, res)
        self.assertEqual(res["inserted"], 2)
        self.assertEqual(res["failed"], 7)
        self.assertEqual(len(res["errors"]), 7)
        self.assertEqual(self.totals()["equipment"], 14)
        ok1 = self.equip_by_code("OK-1")
        ok2 = self.equip_by_code("OK-2")
        self.assertEqual(ok1["status"], "정상")     # 잘못된 상태는 안전하게 기본값
        self.assertEqual(ok2["category"], "임의구분")  # 표준이 아닌 구분은 경고 후 그대로
        self.assertEqual(ok2["status"], "정상")
        self.assertIsNone(self.equip_by_code("BAD-P"))
        self.assertIsNone(self.equip_by_code("CHILD-BAD"))

    def test_all_rows_invalid_commit_returns_400_with_errors(self):
        csv_text = EQ_HEADER + "\n" + "EQ-X,,변압기\n"
        st, _, err = self.import_csv("equipment", csv_text, dry_run=False)
        self.assertEqual(st, 400)
        self.assertIn("유효한 행", err["error"])
        self.assertEqual(len(err["errors"]), 1)
        self.assertEqual(err["errors"][0]["row"], 2)
        self.assertIn("설비명", err["errors"][0]["message"])
        self.assertEqual(self.totals()["equipment"], 12)

    def test_structural_errors(self):
        # 빈 내용
        st, _, err = self.import_csv("equipment", "   \n", dry_run=True)
        self.assertEqual(st, 400)
        # 머리글만 있고 자료 행 없음
        st, _, err = self.import_csv("equipment", EQ_HEADER + "\n\n", dry_run=True)
        self.assertEqual(st, 400)
        self.assertIn("자료 행", err["error"])
        # 잘못된 머리글
        st, _, err = self.import_csv("equipment", "이름,코드\nA,B\n", dry_run=True)
        self.assertEqual(st, 400)
        self.assertIn("머리글", err["error"])
        self.assertIn("설비명", err["error"])
        # 잘못된 type / mode
        st, _, err = self.import_csv("unknown", EQ_HEADER, dry_run=True)
        self.assertEqual(st, 400)
        st, _, err = self.import_csv("equipment", EQ_HEADER + "\nA,B\n", mode="replace", dry_run=True)
        self.assertEqual(st, 400)
        # csv_text 누락
        st, _, err = call(self.port, "POST", "/api/import/csv", {"type": "equipment", "dry_run": True})
        self.assertEqual(st, 400)
        # 모르는 여분 열은 무시하고, 머리글 열 순서가 달라도 이름으로 찾는다
        csv_text = "비고,설비명,설비코드,메모2\n비고값,순서 다른 설비,ORD-1,무시됨\n"
        st, _, prev = self.import_csv("equipment", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["to_insert"], 1)
        self.assertEqual(prev["preview"][0]["name"], "순서 다른 설비")
        self.assertEqual(prev["preview"][0]["code"], "ORD-1")


class TestImportPartsAndLogs(ImportTestCase):
    def test_parts_linked_by_equipment_code_upsert_and_skip(self):
        # 먼저 설비 하나를 가져와서 그 설비코드로 부품을 연결한다
        st, _, res = self.import_csv("equipment", EQ_HEADER + "\nEQ-P1,부품 연결용 설비,서브판넬,MDP-1,3층,,,,\n", dry_run=False)
        self.assertEqual(st, 200, res)
        eq_new = self.equip_by_code("EQ-P1")
        self.assertIsNotNone(eq_new)
        mdp1 = self.equip_by_code("MDP-1")

        csv_text = PARTS_HEADER + "\n" + "".join([
            'NEW-PB,차단기,"정격 100A, 3극",EQ-P1,2,10개,3,자재실 B-2,새 부품\n',
            "NEW-PB2,퓨즈,500V 30A,,1,25,10,자재실 C-1,공용 부품\n",
            "과부하계전기,계전기,정격 22~32A / 전자식,MDP-1,2,9,2,자재실 B-1,업서트 수정\n",
        ])
        st, _, prev = self.import_csv("parts", csv_text, mode="upsert", dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual((prev["to_insert"], prev["to_update"], prev["to_skip"], prev["error_count"]), (2, 1, 0, 0), prev)
        self.assertEqual(self.totals()["parts"], 14)

        st, _, res = self.import_csv("parts", csv_text, mode="upsert", dry_run=False)
        self.assertEqual(st, 200, res)
        self.assertEqual((res["inserted"], res["updated"], res["skipped"]), (2, 1, 0))
        self.assertEqual(self.totals()["parts"], 16)

        pb = self.part_by_name("NEW-PB")
        self.assertIsNotNone(pb)
        self.assertEqual(pb["equipment_id"], eq_new["id"])
        self.assertEqual(pb["equipment_name"], "부품 연결용 설비")
        self.assertEqual(pb["spec"], "정격 100A, 3극")   # 따옴표 안 쉼표
        self.assertEqual(pb["installed_qty"], 2)
        self.assertEqual(pb["stock_qty"], 10)            # '10개' → 10
        self.assertEqual(pb["min_stock"], 3)
        self.assertEqual(pb["location"], "자재실 B-2")
        self.assertFalse(pb["low"])
        self.assertFalse(pb["is_sample"])
        pb2 = self.part_by_name("NEW-PB2")
        self.assertIsNone(pb2["equipment_id"])             # 공용 부품
        self.assertFalse(pb2["low"])                      # 재고 25 > 최소 10 → 여유
        over = self.part_by_name("과부하계전기")
        self.assertEqual(over["equipment_id"], mdp1["id"])
        self.assertEqual(over["stock_qty"], 9)
        self.assertEqual(over["min_stock"], 2)
        self.assertEqual(over["notes"], "업서트 수정")
        self.assertFalse(over["is_sample"])

        # 같은 파일을 skip 모드로 → 모두 건너뜀
        st, _, sk = self.import_csv("parts", csv_text, mode="skip", dry_run=True)
        self.assertEqual(st, 200)
        self.assertEqual((sk["to_insert"], sk["to_update"], sk["to_skip"], sk["error_count"]), (0, 0, 3, 0))
        st, _, sk2 = self.import_csv("parts", csv_text, mode="skip", dry_run=False)
        self.assertEqual(st, 200)
        self.assertEqual(sk2["skipped"], 3)
        self.assertEqual(self.part_by_name("NEW-PB")["stock_qty"], 10)

        # upsert 는 빈 칸을 기존 값으로 유지한다 (재고 칸을 비우고 보관위치만 변경)
        up = PARTS_HEADER + "\nNEW-PB,차단기,\"정격 100A, 3극\",EQ-P1,,,,\"자재실 Z-9\",\n"
        st, _, res2 = self.import_csv("parts", up, mode="upsert", dry_run=False)
        self.assertEqual(st, 200, res2)
        self.assertEqual(res2["updated"], 1)
        pb3 = self.part_by_name("NEW-PB")
        self.assertEqual(pb3["location"], "자재실 Z-9")
        self.assertEqual(pb3["stock_qty"], 10)
        self.assertEqual(pb3["min_stock"], 3)

    def test_parts_validation_errors(self):
        csv_text = PARTS_HEADER + "\n" + "".join([
            "OKP,차단기,100A,MDP-1,1,5,2,A-1,\n",
            ",차단기,100A,MDP-1,1,5,2,A-1,부품명 누락\n",
            "BAD-EQ,차단기,100A,NO-SUCH,1,5,2,A-1,없는 설비코드\n",
            "BAD-NUM,차단기,100A,MDP-1,1,abc,2,A-1,숫자 오류\n",
            "BAD-NEG,차단기,100A,MDP-1,1,-3,2,A-1,음수\n",
        ])
        st, _, prev = self.import_csv("parts", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["to_insert"], 1)
        self.assertEqual(prev["error_count"], 4)
        msgs = {e["row"]: e["message"] for e in prev["errors"]}
        self.assertIn("부품명", msgs[3])
        self.assertIn("NO-SUCH", msgs[4])
        self.assertIn("예비재고", msgs[5])
        self.assertIn("0 이상", msgs[6])

    def test_logs_linked_by_equipment_code_and_part_name_with_stock(self):
        sdp_or = self.equip_by_code("SDP-1A")
        part0 = self.part_by_name("MCCB 3P 100A")
        self.assertEqual(part0["stock_qty"], 3)
        csv_text = LOGS_HEADER + "\n" + "".join([
            "2026-12-18,SDP-1A,부품교체,김철수,MCCB 100A 교체 작업,MCCB 3P 100A,1,일괄 등록 테스트\n",
            "2026.12.17,TR-01,점검,이영희,변압기 외관 점검 아무 이상 없음,,0,\n",
        ])
        st, _, prev = self.import_csv("logs", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual((prev["to_insert"], prev["to_update"], prev["to_skip"], prev["error_count"]), (2, 0, 0, 0), prev)
        self.assertTrue(any(w["row"] == 3 and "정기점검" in w["message"] for w in prev["warnings"]), prev["warnings"])
        self.assertEqual(self.totals()["logs"], 10)
        self.assertEqual(self.part_by_name("MCCB 3P 100A")["stock_qty"], 3)  # dry_run: 재고 변화 없음

        st, _, res = self.import_csv("logs", csv_text, dry_run=False)
        self.assertEqual(st, 200, res)
        self.assertEqual(res["inserted"], 2)
        self.assertEqual(res["updated"], 0)
        self.assertEqual(res["error_count"], 0)
        self.assertEqual(self.totals()["logs"], 12)
        self.assertEqual(self.part_by_name("MCCB 3P 100A")["stock_qty"], 2)  # 재고 차감 (3 → 2)

        st, _, logs = self.get("/api/logs?q=" + urllib.request.quote("일괄 등록 테스트"))
        self.assertEqual(len(logs), 1)
        lg = logs[0]
        self.assertEqual(lg["work_date"], "2026-12-18")
        self.assertEqual(lg["equipment_id"], sdp_or["id"])
        self.assertEqual(lg["equipment_name"], "서브판넬 SDP-1A")
        self.assertEqual(lg["work_type"], "부품교체")
        self.assertEqual(lg["worker"], "김철수")
        self.assertEqual(lg["part_id"], part0["id"])
        self.assertEqual(lg["part_name"], "MCCB 3P 100A")
        self.assertEqual(lg["part_qty_used"], 1)
        self.assertEqual(lg["notes"], "일괄 등록 테스트")
        st, _, logs2 = self.get("/api/logs?q=" + urllib.request.quote("변압기 외관 점검 아무 이상"))
        self.assertEqual(len(logs2), 1)
        self.assertEqual(logs2[0]["work_date"], "2026-12-17")
        self.assertEqual(logs2[0]["work_type"], "정기점검")

        # skip 모드는 기존과 완전히 같은 행을 건너뛴다
        st, _, sk = self.import_csv("logs", csv_text, mode="skip", dry_run=True)
        self.assertEqual(st, 200, sk)
        self.assertEqual((sk["to_insert"], sk["to_skip"], sk["error_count"]), (0, 2, 0), sk)
        # 한 배치 안에서 같은 부품을 여러 번 쓰면 누적 재고로 미리 검사한다 (현재 2개 남음)
        csv_two = LOGS_HEADER + "\n" + (
            "2026-12-20,SDP-1A,부품교체,김철수,누적 차감 시험 1,MCCB 3P 100A,2,\n"
            "2026-12-20,SDP-1A,부품교체,김철수,누적 차감 시험 2,MCCB 3P 100A,1,\n"
        )
        st, _, prev2 = self.import_csv("logs", csv_two, dry_run=True)
        self.assertEqual(st, 200, prev2)
        self.assertEqual((prev2["to_insert"], prev2["error_count"]), (1, 1), prev2)
        self.assertIn("재고가 부족", prev2["errors"][0]["message"])
        self.assertEqual(prev2["errors"][0]["row"], 3)
        st, _, res2 = self.import_csv("logs", csv_two, dry_run=False)
        self.assertEqual(st, 200, res2)
        self.assertEqual((res2["inserted"], res2["failed"]), (1, 1))
        self.assertEqual(self.part_by_name("MCCB 3P 100A")["stock_qty"], 0)
        self.assertEqual(self.totals()["logs"], 13)

    def test_logs_validation_and_deduct_stock_option(self):
        csv_text = LOGS_HEADER + "\n" + "".join([
            "2026-12-10,MDP-1,정기점검,박철호,차감 테스트 기록,MCCB 3P 200A,2,옵션 테스트\n",
            ",SDP-1A,정기점검,박철호,작업일이 비어 있음,,0,\n",                   # 3: 경고 + 오늘 날짜
            "2026-12-11,NOPE,정기점검,박철호,없는 설비코드,,0,\n",                   # 4: 설비코드 오류
            "2026-12-11,SDP-1A,이상한구분,박철호,알 수 없는 작업구분,,0,\n",          # 5: 경고 + 정기점검
            "2026-12-11,SDP-1A,부품교체,박철호,,,0,\n",                            # 6: 작업내용 누락
            "2026-12-11,SDP-1A,부품교체,박철호,수량만 있음,,3,\n",                   # 7: 부품명 없이 수량
            "2026-12-11,SDP-1A,부품교체,박철호,없는 부품 사용,없는부품,1,\n",          # 8: 부품명 오류
            "2026-12-11,SDP-1A,부품교체,박철호,재고 부족,MCCB 3P 100A,99,\n",        # 9: 재고 부족
        ])
        stock_before = self.part_by_name("MCCB 3P 200A")["stock_qty"]
        self.assertEqual(stock_before, 2)
        st, _, prev = self.import_csv("logs", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["to_insert"], 3)
        self.assertEqual(prev["error_count"], 5)
        errs = {e["row"]: e["message"] for e in prev["errors"]}
        self.assertIn("NOPE", errs[4])
        self.assertIn("작업내용", errs[6])
        self.assertIn("사용부품명", errs[7])
        self.assertIn("없는부품", errs[8])
        self.assertIn("재고가 부족", errs[9])
        self.assertTrue(any(w["row"] == 3 and "작업일" in w["message"] for w in prev["warnings"]))
        self.assertTrue(any(w["row"] == 5 and "정기점검" in w["message"] for w in prev["warnings"]))
        self.assertEqual(self.part_by_name("MCCB 3P 200A")["stock_qty"], 2)  # dry_run

        # 오류 없는 3행만 등록되고, 재고는 2 → 0으로 차감된다
        st, _, res = self.import_csv("logs", csv_text, dry_run=False)
        self.assertEqual(st, 200, res)
        self.assertEqual(res["inserted"], 3)
        self.assertEqual(res["failed"], 5)
        self.assertEqual(self.part_by_name("MCCB 3P 200A")["stock_qty"], 0)
        st, _, lg = self.get("/api/logs?q=" + urllib.request.quote("차감 테스트 기록"))
        self.assertEqual(len(lg), 1)
        self.assertEqual(lg[0]["part_name"], "MCCB 3P 200A")
        self.assertEqual(lg[0]["part_qty_used"], 2)

        # deduct_stock False → 재고 차감 없이 이력에 부품 연결만 기록 (재고 0개 상태에서 2개 사용)
        csv_nodeduct = LOGS_HEADER + "\n" + "2026-12-12,MDP-1,정기점검,박철호,재고 차감 없이 기록,MCCB 3P 200A,2,옵션 테스트\n"
        st, _, prev_nd = self.import_csv("logs", csv_nodeduct, dry_run=True, extra={"deduct_stock": False})
        self.assertEqual(st, 200, prev_nd)
        self.assertEqual(prev_nd["to_insert"], 1)
        st, _, res_nd = self.import_csv("logs", csv_nodeduct, dry_run=False, extra={"deduct_stock": False})
        self.assertEqual(st, 200, res_nd)
        self.assertEqual(res_nd["inserted"], 1)
        self.assertEqual(self.part_by_name("MCCB 3P 200A")["stock_qty"], 0)  # 변화 없음
        st, _, lg2 = self.get("/api/logs?q=" + urllib.request.quote("재고 차감 없이 기록"))
        self.assertEqual(len(lg2), 1)
        self.assertEqual(lg2[0]["part_name"], "MCCB 3P 200A")
        self.assertEqual(lg2[0]["part_qty_used"], 2)
        # 재고 차감을 켰다면(재고 0개, 필요 3개) 부족 오류로 400
        st, _, err = self.import_csv("logs", LOGS_HEADER + "\n2026-12-13,MDP-1,부품교체,박철호,재고 초과 시도,MCCB 3P 200A,3,\n", dry_run=False)
        self.assertEqual(st, 400, err)
        self.assertIn("재고가 부족", err["errors"][0]["message"])
        self.assertEqual(self.part_by_name("MCCB 3P 200A")["stock_qty"], 0)

    def test_excel_tab_paste_is_accepted_for_parts(self):
        tsv = (PARTS_HEADER.replace(",", "\t") + "\n"
               + "TAB-부품\t퓨즈\t500V 10A\t\t1\t4\t2\tA-3\t탭 구분 붙여넣기\n")
        st, _, prev = self.import_csv("parts", tsv, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["to_insert"], 1)
        self.assertEqual(prev["preview"][0]["name"], "TAB-부품")
        self.assertEqual(prev["preview"][0]["stock_qty"], 4)

    def test_dry_run_does_not_trigger_auto_backup_but_commit_does(self):
        bdir = os.path.join(self.tmp, "backup_import")
        st, _, s = self.put("/api/settings", {"backup_dir": bdir, "backup_keep": 30, "backup_interval_minutes": 0.05})
        self.assertEqual(st, 200)
        wait_until(lambda: (self.get("/api/settings")[2]["last_backup"] or {}).get("status") == "ok", timeout=8, msg="first auto backup")
        files_before = len(self.backup_files(bdir))
        self.assertEqual(files_before, 1)

        csv_text = EQ_HEADER + "\nIMP-BK,백업 확인 설비,변압기,,1층,,,,\n"
        st, _, prev = self.import_csv("equipment", csv_text, dry_run=True)
        self.assertEqual(st, 200)
        self.assertEqual(prev["to_insert"], 1)
        time.sleep(1.2)
        # dry_run 은 DB 도, 백업도 바꾸지 않는다
        self.assertEqual(self.totals()["equipment"], 12)
        self.assertEqual(len(self.backup_files(bdir)), files_before)

        # 실제 등록은 자동 백업을 예약한다 (간격 도래 후 새 백업 파일 생성)
        st, _, res = self.import_csv("equipment", csv_text, dry_run=False)
        self.assertEqual(st, 200, res)
        self.assertTrue(res.get("backup_requested"))
        wait_until(lambda: len(self.backup_files(bdir)) >= files_before + 1, timeout=10, msg="auto backup after import commit")
        newest = os.path.join(bdir, self.backup_files(bdir)[-1])
        info = inspect_sqlite(newest)
        self.assertEqual(info["integrity"], "ok")
        self.assertIn("백업 확인 설비", info["equipment_names"])
        self.assertEqual(info["counts"]["equipment"], 13)


# ======================================================================
#  v1.1 — 편집 비밀번호 잠금
# ======================================================================

class TestEditPasswordLock(ServerTestCase):
    def hdr(self, token):
        return {"X-Edit-Token": token}

    def test_disabled_by_default_and_never_exposes_hash(self):
        st, _, s = self.get("/api/settings")
        self.assertEqual(st, 200)
        self.assertFalse(s["edit_lock_enabled"])
        self.assertNotIn("edit_password_hash", s)
        self.assertNotIn("edit_password_salt", s)
        st, _, info = self.get("/api/server-info")
        self.assertEqual(st, 200)
        self.assertFalse(info["edit_lock_enabled"])
        self.assertNotIn("edit_password_hash", info)
        st, _, stt = self.get("/api/auth/status")
        self.assertEqual(st, 200)
        self.assertFalse(stt["edit_lock_enabled"])
        self.assertTrue(stt["unlocked"])
        # 잠금이 꺼져 있으면 토큰 없이 편집 가능
        st, _, eq = self.post("/api/equipment", {"name": "잠금 꺼짐 테스트 설비"})
        self.assertEqual(st, 201)
        # 잠금 꺼짐 상태의 unlock 은 토큰 없이 200
        st, _, res = self.post("/api/auth/unlock", {"password": "아무거나"})
        self.assertEqual(st, 200)
        self.assertFalse(res["edit_lock_enabled"])

    def test_enable_lock_blocks_mutations_but_keeps_gets_open(self):
        st, _, res = self.put("/api/settings", {"edit_password": "1234"})
        self.assertEqual(st, 200, res)
        self.assertTrue(res["edit_lock_enabled"])
        token = res.get("token")
        self.assertTrue(token)
        self.assertEqual(res.get("expires_in"), 12 * 3600)
        self.assertNotIn("edit_password_hash", res)
        self.assertNotIn("edit_password_salt", res)
        self.assertNotIn("1234", json.dumps(res, ensure_ascii=False))

        # settings.json 에는 해시+소금만 저장되고 원문 비밀번호는 저장되지 않는다
        with open(self.settings_path, "r", encoding="utf-8") as f:
            raw_settings = f.read()
        saved = json.loads(raw_settings)
        self.assertRegex(saved["edit_password_hash"], r"^[0-9a-f]{64}$")
        self.assertTrue(saved["edit_password_salt"])
        self.assertNotIn("1234", raw_settings)

        st, _, s = self.get("/api/settings")
        self.assertTrue(s["edit_lock_enabled"])
        self.assertNotIn("edit_password_hash", s)
        st, _, info = self.get("/api/server-info")
        self.assertTrue(info["edit_lock_enabled"])

        # --- GET 은 모두 열려 있다 (토큰 없이 200) ---
        open_paths = ["/api/dashboard", "/api/equipment", "/api/equipment/1", "/api/parts", "/api/logs",
                      "/api/settings", "/api/server-info", "/api/ping", "/api/auth/status"]
        for p in open_paths:
            st, _, _ = self.get(p)
            self.assertEqual(st, 200, p)
        for p in ("/api/export/csv?type=equipment", "/api/export/csv?type=parts", "/api/export/csv?type=logs",
                  "/api/backup?format=db", "/api/backup?format=json",
                  "/api/import/template?type=equipment", "/api/import/template?type=parts", "/api/import/template?type=logs"):
            st, _, _ = self.get(p, expect_json=False)
            self.assertEqual(st, 200, p)

        # --- 편집(POST/PUT/DELETE)은 토큰 없이 모두 401 ---
        eq1 = call(self.port, "GET", "/api/equipment")[2][0]
        part1 = call(self.port, "GET", "/api/parts")[2][0]
        log1 = call(self.port, "GET", "/api/logs")[2][0]
        blocked = [
            ("POST", "/api/equipment", {"name": "토큰 없는 설비"}),
            ("PUT", "/api/equipment/%d" % eq1["id"], {"name": "토큰 없는 수정"}),
            ("DELETE", "/api/equipment/%d" % eq1["id"], None),
            ("POST", "/api/parts", {"name": "토큰 없는 부품"}),
            ("PUT", "/api/parts/%d" % part1["id"], {"stock_qty": 1}),
            ("POST", "/api/parts/%d/adjust" % part1["id"], {"delta": 1}),
            ("DELETE", "/api/parts/%d" % part1["id"], None),
            ("POST", "/api/logs", {"description": "토큰 없는 이력"}),
            ("DELETE", "/api/logs/%d" % log1["id"], None),
            ("POST", "/api/import/csv", {"type": "equipment", "csv_text": EQ_HEADER + "\nX,Y\n", "mode": "upsert", "dry_run": True}),
            ("POST", "/api/sample/clear", {"all": True}),
            ("POST", "/api/sample/load", {}),
            ("PUT", "/api/settings", {"backup_keep": 10}),
            ("POST", "/api/backup/now", {}),
        ]
        for method, path, body in blocked:
            st, _, err = call(self.port, method, path, body)
            self.assertEqual(st, 401, (method, path, err))
            self.assertEqual(err["error"], "편집 잠금이 켜져 있습니다. 비밀번호를 입력해 주세요.", (method, path))
            self.assertTrue(err.get("edit_lock_enabled"))
        # 잘못된 토큰도 401
        st, _, err = call(self.port, "POST", "/api/equipment", {"name": "가짜 토큰"}, headers={"X-Edit-Token": "bogus-token"})
        self.assertEqual(st, 401)
        # 차단 중 DB 는 그대로다
        self.assertEqual(self.get("/api/dashboard")[2]["totals"], {"equipment": 12, "parts": 14, "logs": 10})
        # GET /api/auth/status 는 토큰 유무를 알려 준다
        self.assertFalse(self.get("/api/auth/status")[2]["unlocked"])
        st, _, stt = call(self.port, "GET", "/api/auth/status", headers=self.hdr(token))
        self.assertEqual(st, 200)
        self.assertTrue(stt["unlocked"])

        # --- 발급받은 토큰으로는 편집 가능 ---
        st, _, created = call(self.port, "POST", "/api/equipment", {"name": "잠금 통과 설비"}, headers=self.hdr(token))
        self.assertEqual(st, 201, created)
        st, _, err = call(self.port, "POST", "/api/import/csv",
                          {"type": "equipment", "csv_text": EQ_HEADER + "\nLOCK-OK,토큰 가져오기,변압기,,,," + ",,정상,,,\n",
                           "mode": "upsert", "dry_run": False}, headers=self.hdr(token))
        self.assertEqual(st, 200, err)
        self.assertEqual(err["inserted"], 1)

    def test_unlock_wrong_password_403_and_right_password_issues_token(self):
        st, _, res = self.put("/api/settings", {"edit_password": "secret-pw"})
        self.assertEqual(st, 200)
        enable_token = res["token"]

        # 틀린 비밀번호 / 빈 비밀번호 / 누락 → 403, 토큰 없음
        for body in ({"password": "wrong"}, {"password": ""}, {}, {"password": 1234}, {"password": "SECRET-PW"}):
            st, _, err = call(self.port, "POST", "/api/auth/unlock", body)
            self.assertEqual(st, 403, body)
            self.assertEqual(err["error"], "비밀번호가 올바르지 않습니다.")
            self.assertNotIn("token", err)

        st, _, ok = call(self.port, "POST", "/api/auth/unlock", {"password": "secret-pw"})
        self.assertEqual(st, 200, ok)
        token = ok["token"]
        self.assertTrue(token)
        self.assertTrue(ok["unlocked"])
        self.assertEqual(ok["expires_in"], 12 * 3600)
        self.assertNotIn("edit_password_hash", ok)

        st, _, stt = call(self.port, "GET", "/api/auth/status", headers=self.hdr(token))
        self.assertTrue(stt["unlocked"])
        st, _, stt2 = call(self.port, "GET", "/api/auth/status", headers=self.hdr("bogus"))
        self.assertFalse(stt2["unlocked"])

        # 잠금 해제 후 편집 허용
        st, _, part = call(self.port, "POST", "/api/parts", {"name": "해제 후 부품", "stock_qty": 2, "min_stock": 1}, headers=self.hdr(token))
        self.assertEqual(st, 201)
        st, _, adj = call(self.port, "POST", "/api/parts/%d/adjust" % part["id"], {"delta": 1}, headers=self.hdr(token))
        self.assertEqual(st, 200)
        self.assertEqual(adj["stock_qty"], 3)
        st, _, upd = call(self.port, "PUT", "/api/equipment/1", {"notes": "토큰으로 수정"}, headers=self.hdr(token))
        self.assertEqual(st, 200)
        st, _, delp = call(self.port, "DELETE", "/api/parts/%d" % part["id"], headers=self.hdr(token))
        self.assertEqual(st, 200)

        # POST /api/auth/lock → 이 토큰 폐기, 다시 401
        st, _, locked = call(self.port, "POST", "/api/auth/lock", {}, headers=self.hdr(token))
        self.assertEqual(st, 200)
        self.assertTrue(locked["locked"])
        st, _, err = call(self.port, "POST", "/api/equipment", {"name": "잠긴 뒤 시도"}, headers=self.hdr(token))
        self.assertEqual(st, 401)
        # 처음 발급된 토큰은 여전히 유효 (다른 브라우저에 해당)
        st, _, still = call(self.port, "POST", "/api/equipment", {"name": "다른 브라우저 토큰"}, headers=self.hdr(enable_token))
        self.assertEqual(st, 201, still)

    def test_change_password_disable_lock_validation_and_restart_persistence(self):
        # 비밀번호 규칙 검증
        st, _, err = self.put("/api/settings", {"edit_password": "12"})
        self.assertEqual(st, 400)
        self.assertIn("4자 이상", err["error"])
        st, _, err = self.put("/api/settings", {"edit_lock_enabled": True})
        self.assertEqual(st, 400)
        self.assertIn("비밀번호", err["error"])
        self.assertFalse(self.get("/api/settings")[2]["edit_lock_enabled"])

        # 켜기
        st, _, res = self.put("/api/settings", {"edit_password": "first-pw"})
        self.assertEqual(st, 200)
        t1 = res["token"]
        self.assertTrue(self.get("/api/settings")[2]["edit_lock_enabled"])

        # 비밀번호 변경 → 기존 토큰 폐기, 새 토큰 발급
        st, _, res2 = call(self.port, "PUT", "/api/settings", {"edit_password": "second-pw"}, headers=self.hdr(t1))
        self.assertEqual(st, 200, res2)
        t2 = res2["token"]
        self.assertTrue(t2)
        self.assertNotEqual(t1, t2)
        st, _, _ = call(self.port, "POST", "/api/equipment", {"name": "t1 사용 시도"}, headers=self.hdr(t1))
        self.assertEqual(st, 401)
        st, _, eq = call(self.port, "POST", "/api/equipment", {"name": "t2 사용"}, headers=self.hdr(t2))
        self.assertEqual(st, 201, eq)
        st, _, _ = call(self.port, "POST", "/api/auth/unlock", {"password": "first-pw"})
        self.assertEqual(st, 403)
        st, _, ok = call(self.port, "POST", "/api/auth/unlock", {"password": "second-pw"})
        self.assertEqual(st, 200)

        # 잠금 끄기 (토큰 필요) → 해시 삭제, 토큰 없이 편집 가능
        st, _, _ = call(self.port, "PUT", "/api/settings", {"edit_lock_enabled": False})
        self.assertEqual(st, 401)
        st, _, off = call(self.port, "PUT", "/api/settings", {"edit_lock_enabled": False}, headers=self.hdr(t2))
        self.assertEqual(st, 200, off)
        self.assertFalse(off["edit_lock_enabled"])
        self.assertNotIn("token", off)
        with open(self.settings_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["edit_password_hash"], "")
        self.assertEqual(saved["edit_password_salt"], "")
        st, _, eq2 = self.post("/api/equipment", {"name": "잠금 끈 뒤 토큰 없이"})
        self.assertEqual(st, 201, eq2)
        st, _, stt = self.get("/api/auth/status")
        self.assertFalse(stt["edit_lock_enabled"])
        self.assertTrue(stt["unlocked"])

        # 다시 켜고 서버 재시작 → 잠금 유지, 기존 토큰(메모리)은 무효, 비밀번호로 다시 해제 가능
        st, _, res3 = self.put("/api/settings", {"edit_password": "restart-pw"})
        self.assertEqual(st, 200)
        t3 = res3["token"]
        self.assertEqual(self._restart_server(), 0)
        st, _, s = self.get("/api/settings")
        self.assertTrue(s["edit_lock_enabled"])
        st, _, err = call(self.port, "POST", "/api/equipment", {"name": "재시작 후 옛 토큰"}, headers=self.hdr(t3))
        self.assertEqual(st, 401)
        self.assertIn("편집 잠금", err["error"])
        st, _, ok2 = call(self.port, "POST", "/api/auth/unlock", {"password": "restart-pw"})
        self.assertEqual(st, 200)
        t4 = ok2["token"]
        st, _, eq3 = call(self.port, "POST", "/api/equipment", {"name": "재시작 후 새 토큰"}, headers=self.hdr(t4))
        self.assertEqual(st, 201, eq3)


# ======================================================================
#  v1.2 — 사용자 확장형 설비 분류 (/api/categories)
# ======================================================================

class CategoriesTestCase(ServerTestCase):
    def get_categories(self):
        st, _, info = self.get("/api/categories")
        self.assertEqual(st, 200, info)
        return info

    def put_categories(self, cats, token=None):
        headers = {"X-Edit-Token": token} if token else None
        return call(self.port, "PUT", "/api/categories", {"categories": cats}, headers=headers)

    def import_csv(self, typ, csv_text, mode="upsert", dry_run=True, token=None):
        body = {"type": typ, "csv_text": csv_text, "mode": mode, "dry_run": dry_run}
        headers = {"X-Edit-Token": token} if token else None
        return call(self.port, "POST", "/api/import/csv", body, headers=headers)

    def equip_by_code(self, code):
        st, _, items = self.get("/api/equipment")
        self.assertEqual(st, 200)
        for e in items:
            if e["code"] == code:
                return e
        return None


class TestCategories(CategoriesTestCase):
    def test_default_categories_include_new_types(self):
        info = self.get_categories()
        for c in ("변전실", "변압기", "메인판넬", "서브판넬", "발전기", "UPS", "외등설비", "피뢰설비", "기타"):
            self.assertIn(c, info["categories"])
            self.assertIn(c, info["default_categories"])
        self.assertEqual(info["custom_categories"], [])
        self.assertEqual(info["protected"], ["기타"])
        self.assertEqual(info["usage"]["변전실"], 2)
        self.assertEqual(info["usage"]["서브판넬"], 3)
        self.assertEqual(info["usage"]["발전기"], 1)   # 샘플 e12 자가발전기 제어반이 발전기 분류 사용
        self.assertEqual(info["usage"]["UPS"], 0)
        self.assertEqual(info["usage"]["기타"], 0)
        self.assertEqual(info["other_in_use"], {})
        # /api/settings 에도 같은 분류 목록이 포함된다
        st, _, s = self.get("/api/settings")
        self.assertEqual(st, 200)
        self.assertEqual(s["categories"], info["categories"])

    def test_add_custom_category_equipment_csv_and_restart_persistence(self):
        cats = self.get_categories()["categories"]
        st, _, res = self.put_categories(cats + ["축전지반"])
        self.assertEqual(st, 200, res)
        self.assertIn("축전지반", res["categories"])
        self.assertEqual(res["custom_categories"], ["축전지반"])
        self.assertEqual(res["usage"]["축전지반"], 0)

        # 1) 새 분류로 설비 추가
        st, _, eq = self.post("/api/equipment", {"name": "축전지반 DC-1", "code": "BAT-1", "category": "축전지반"})
        self.assertEqual(st, 201, eq)
        self.assertEqual(eq["category"], "축전지반")
        self.assertEqual(self.get_categories()["usage"]["축전지반"], 1)

        # 2) CSV 가져오기 — 이미 설정된 새 분류(축전지반)는 경고 없이 그대로 통과
        csv_text = EQ_HEADER + "\nBAT-2,축전지반 DC-2,축전지반,BAT-1,본관 지하 1층,,,,정상,,,\n"
        st, _, prev = self.import_csv("equipment", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["to_insert"], 1)
        self.assertEqual(prev["error_count"], 0)
        self.assertEqual([w for w in prev["warnings"] if "축전지반" in w["message"]], [])
        self.assertEqual(prev["new_categories"], [])
        st, _, done = self.import_csv("equipment", csv_text, dry_run=False)
        self.assertEqual(st, 200, done)
        self.assertEqual(done["inserted"], 1)
        self.assertEqual(done["categories_added"], [])
        self.assertEqual(self.equip_by_code("BAT-2")["category"], "축전지반")
        self.assertEqual(self.equip_by_code("BAT-2")["parent_name"], "축전지반 DC-1")

        # 3) CSV 가져오기 — 목록에 없던 새 분류(정류기)는 주의로 알리고 커밋 시 새 분류로 자동 등록
        csv_text2 = EQ_HEADER + "\nRECT-1,정류기 R-1,정류기,,,,,,정상,,,\n"
        st, _, prev2 = self.import_csv("equipment", csv_text2, dry_run=True)
        self.assertEqual(st, 200, prev2)
        self.assertEqual(prev2["new_categories"], ["정류기"])
        self.assertTrue(any("정류기" in w["message"] for w in prev2["warnings"]))
        self.assertNotIn("정류기", self.get_categories()["categories"])   # 미리보기는 설정을 바꾸지 않는다
        st, _, done2 = self.import_csv("equipment", csv_text2, dry_run=False)
        self.assertEqual(st, 200, done2)
        self.assertEqual(done2["categories_added"], ["정류기"])
        self.assertIn("정류기", done2["categories"])
        info = self.get_categories()
        self.assertIn("정류기", info["categories"])
        self.assertEqual(info["usage"]["정류기"], 1)
        self.assertEqual(info["custom_categories"], ["축전지반", "정류기"])

        # 4) 서버 재시작 후에도 유지 (settings.json 영속화)
        self.assertEqual(self._restart_server(), 0)
        info2 = self.get_categories()
        self.assertIn("축전지반", info2["categories"])
        self.assertIn("정류기", info2["categories"])
        self.assertEqual(info2["custom_categories"], ["축전지반", "정류기"])
        self.assertEqual(self.equip("축전지반 DC-1")["category"], "축전지반")
        self.assertEqual(self.equip_by_code("RECT-1")["category"], "정류기")
        with open(self.settings_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertIn("축전지반", saved["categories"])
        self.assertIn("정류기", saved["categories"])

    def test_remove_category_rules(self):
        cats = self.get_categories()["categories"]
        st, _, res = self.put_categories(cats + ["미사용분류", "사용중분류"])
        self.assertEqual(st, 200, res)
        st, _, eq = self.post("/api/equipment", {"name": "사용중 설비", "category": "사용중분류"})
        self.assertEqual(st, 201)

        # 설비에서 사용 중인 분류는 삭제 불가 (409)
        cur = self.get_categories()["categories"]
        st, _, err = self.put_categories([c for c in cur if c != "사용중분류"])
        self.assertEqual(st, 409, err)
        self.assertIn("사용중분류", err["error"])
        self.assertIn("사용 중", err["error"])
        self.assertEqual(err["in_use"], 1)
        self.assertIn("사용중분류", self.get_categories()["categories"])

        # 사용 중이 아닌 사용자 분류는 삭제 가능
        st, _, res2 = self.put_categories([c for c in cur if c != "미사용분류"])
        self.assertEqual(st, 200, res2)
        self.assertNotIn("미사용분류", res2["categories"])
        self.assertIn("사용중분류", res2["categories"])

        # 기본 분류 '기타'는 사용하지 않아도 삭제 불가 (400)
        st, _, err2 = self.put_categories([c for c in res2["categories"] if c != "기타"])
        self.assertEqual(st, 400, err2)
        self.assertIn("기타", err2["error"])
        self.assertIn("삭제할 수 없습니다", err2["error"])

        # 샘플 설비가 쓰는 기본 분류 '발전기'도 사용 중이면 삭제 불가 (409)
        st, _, err3 = self.put_categories([c for c in res2["categories"] if c != "발전기"])
        self.assertEqual(st, 409, err3)
        self.assertIn("발전기", err3["error"])
        self.assertEqual(err3["in_use"], 1)

    def test_category_payload_validation(self):
        st, _, err = call(self.port, "PUT", "/api/categories", {})
        self.assertEqual(st, 400, err)
        self.assertIn("categories", err["error"])
        st, _, err = call(self.port, "PUT", "/api/categories", {"categories": "변전실"})
        self.assertEqual(st, 400)
        st, _, err = call(self.port, "PUT", "/api/categories", {"categories": []})
        self.assertEqual(st, 400)
        st, _, err = call(self.port, "PUT", "/api/categories", {"categories": ["변전실", "   "]})
        self.assertEqual(st, 400)
        st, _, err = call(self.port, "PUT", "/api/categories", {"categories": ["가" * 41]})
        self.assertEqual(st, 400)
        st, _, err = call(self.port, "PUT", "/api/categories", {"categories": ["분류%d" % i for i in range(101)]})
        self.assertEqual(st, 400)
        st, _, err = call(self.port, "PUT", "/api/categories", {"categories": ["변전실", 3]})
        self.assertEqual(st, 400)

        # 중복은 제거되고 앞뒤 공백은 정리된다
        cats = self.get_categories()["categories"]
        st, _, res = self.put_categories(cats + ["  여분  ", "여분"])
        self.assertEqual(st, 200, res)
        self.assertEqual(res["categories"].count("여분"), 1)
        self.assertEqual(res["categories"], cats + ["여분"])
        # 거부된 요청은 기존 목록을 바꾸지 않는다
        st, _, _ = call(self.port, "PUT", "/api/categories", {"categories": []})
        self.assertEqual(st, 400)
        self.assertEqual(self.get_categories()["categories"], cats + ["여분"])

    def test_categories_can_also_be_updated_via_settings(self):
        cats = self.get_categories()["categories"]
        st, _, res = self.put("/api/settings", {"categories": cats + ["태양광"]})
        self.assertEqual(st, 200, res)
        self.assertIn("태양광", res["categories"])
        self.assertIn("태양광", self.get_categories()["categories"])
        # 사용 중인 분류 제거는 /api/settings 로도 거부된다
        now = res["categories"]
        st, _, err = self.put("/api/settings", {"categories": [c for c in now if c != "변전실"]})
        self.assertEqual(st, 409, err)
        self.assertIn("변전실", err["error"])


class TestCategoriesEditLock(CategoriesTestCase):
    def hdr(self, token):
        return {"X-Edit-Token": token}

    def test_edit_lock_protects_category_modification(self):
        # 잠금 켜기 → 새 토큰 발급
        st, _, res = self.put("/api/settings", {"edit_password": "cat-pw"})
        self.assertEqual(st, 200, res)
        token = res["token"]
        self.assertTrue(token)
        before = self.get_categories()["categories"]

        # 조회(GET)는 토큰 없이 열려 있다
        st, _, info = self.get("/api/categories")
        self.assertEqual(st, 200)
        self.assertEqual(info["categories"], before)

        # 분류 변경(PUT)은 토큰 없이 401
        st, _, err = self.put_categories(before + ["차단시험"])
        self.assertEqual(st, 401, err)
        self.assertTrue(err.get("edit_lock_enabled"))
        self.assertIn("편집 잠금", err["error"])
        st, _, err = self.put_categories(before + ["차단시험"], token="wrong-token")
        self.assertEqual(st, 401)
        # /api/settings 로 우회해도 401
        st, _, err = self.put("/api/settings", {"categories": before + ["차단시험"]})
        self.assertEqual(st, 401)
        # 차단 중에는 분류 목록이 바뀌지 않는다
        self.assertEqual(self.get_categories()["categories"], before)

        # 올바른 토큰이면 허용
        st, _, ok = self.put_categories(before + ["차단시험"], token=token)
        self.assertEqual(st, 200, ok)
        self.assertIn("차단시험", ok["categories"])

        # 새로 잠금 해제한 토큰도 사용 가능하고, 잠그면(토큰 폐기) 다시 401
        st, _, un = call(self.port, "POST", "/api/auth/unlock", {"password": "cat-pw"})
        self.assertEqual(st, 200, un)
        t2 = un["token"]
        st, _, locked = call(self.port, "POST", "/api/auth/lock", {}, headers=self.hdr(t2))
        self.assertEqual(st, 200, locked)
        st, _, err = self.put_categories(ok["categories"] + ["차단시험2"], token=t2)
        self.assertEqual(st, 401)
        # 잠금이 켜진 채 서버를 재시작해도 토큰 없이는 여전히 401
        self.assertEqual(self._restart_server(), 0)
        st, _, err = self.put_categories(ok["categories"] + ["차단시험2"])
        self.assertEqual(st, 401)
        st, _, err = self.put_categories(ok["categories"] + ["차단시험2"], token=token)
        self.assertEqual(st, 401)   # 재시작으로 메모리 토큰 소멸


# ======================================================================
#  v1.3 — 설비 항목 설정(No-Code) · 사용자 항목 · 동적 CSV · 배경 실행(PID)
# ======================================================================

class FieldsTestCase(ServerTestCase):
    def get_fields(self):
        st, _, info = self.get("/api/fields")
        self.assertEqual(st, 200, info)
        return info

    def put_fields(self, body, token=None):
        headers = {"X-Edit-Token": token} if token else None
        return call(self.port, "PUT", "/api/fields", body, headers=headers)

    def payload_from(self, info, custom=None, builtin_overrides=None):
        builtin = {}
        for f in info["builtin_fields"]:
            builtin[f["key"]] = {"visible": f["visible"], "label": f["label"]}
        for k, v in (builtin_overrides or {}).items():
            builtin[k] = v
        if custom is None:
            custom = [{"key": c["key"], "label": c["label"], "type": c["type"],
                       "options": c.get("options") or [], "visible": c["visible"]} for c in info["custom_fields"]]
        return {"builtin": builtin, "custom": custom}

    def add_custom(self, defs):
        info = self.get_fields()
        custom = [{"key": c["key"], "label": c["label"], "type": c["type"],
                   "options": c.get("options") or [], "visible": c["visible"]} for c in info["custom_fields"]]
        custom.extend(defs)
        st, _, res = self.put_fields(self.payload_from(info, custom=custom))
        self.assertEqual(st, 200, res)
        return res

    def import_csv(self, typ, csv_text, mode="upsert", dry_run=True, token=None):
        body = {"type": typ, "csv_text": csv_text, "mode": mode, "dry_run": dry_run}
        headers = {"X-Edit-Token": token} if token else None
        return call(self.port, "POST", "/api/import/csv", body, headers=headers)

    def equip_by_code(self, code):
        st, _, items = self.get("/api/equipment")
        self.assertEqual(st, 200)
        for e in items:
            if e["code"] == code:
                return e
        return None


class TestFieldsConfig(FieldsTestCase):
    def test_default_fields_configuration(self):
        info = self.get_fields()
        self.assertEqual([c["key"] for c in info["core_fields"]], ["name", "code", "category", "parent_id", "status"])
        for c in info["core_fields"]:
            self.assertTrue(c["required"])
        builtin = info["builtin_fields"]
        self.assertEqual([f["key"] for f in builtin],
                         ["location", "voltage", "capacity", "current_rating", "last_inspected", "next_inspection", "notes"])
        self.assertEqual([f["label"] for f in builtin],
                         ["설치위치", "전압", "용량", "정격전류", "최근 점검일", "차기 점검일", "비고"])
        for f in builtin:
            self.assertTrue(f["visible"])
            self.assertFalse(f["custom"])
        self.assertEqual(info["custom_fields"], [])
        self.assertEqual(len(info["fields"]), 7)
        # /api/settings 에도 항목 설정이 포함된다
        st, _, s = self.get("/api/settings")
        self.assertEqual(st, 200)
        self.assertIn("equipment_fields", s)
        self.assertEqual(set(s["equipment_fields"]["builtin"].keys()), {f["key"] for f in builtin})
        self.assertEqual(s["equipment_fields"]["custom"], [])

    def test_toggle_visibility_label_and_restart_persistence(self):
        st, _, res = self.put_fields({"builtin": {"last_inspected": {"visible": False},
                                                   "next_inspection": {"visible": False},
                                                   "voltage": {"label": "전압(V)"}}})
        self.assertEqual(st, 200, res)
        self.assertTrue(res["changed"])
        vis = {f["key"]: f["visible"] for f in res["builtin_fields"]}
        self.assertFalse(vis["last_inspected"])
        self.assertFalse(vis["next_inspection"])
        self.assertTrue(vis["location"])
        self.assertEqual({f["key"]: f["label"] for f in res["builtin_fields"]}["voltage"], "전압(V)")

        info = self.get_fields()
        self.assertFalse({f["key"]: f["visible"] for f in info["builtin_fields"]}["last_inspected"])
        self.assertEqual({f["key"]: f["label"] for f in info["builtin_fields"]}["voltage"], "전압(V)")
        st, _, s = self.get("/api/settings")
        self.assertFalse(s["equipment_fields"]["builtin"]["next_inspection"]["visible"])
        with open(self.settings_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertIn("equipment_fields", saved)
        self.assertFalse(saved["equipment_fields"]["builtin"]["last_inspected"]["visible"])
        self.assertEqual(saved["equipment_fields"]["builtin"]["voltage"]["label"], "전압(V)")

        # 재시작 후에도 유지
        self.assertEqual(self._restart_server(), 0)
        info2 = self.get_fields()
        self.assertFalse({f["key"]: f["visible"] for f in info2["builtin_fields"]}["next_inspection"])
        self.assertEqual({f["key"]: f["label"] for f in info2["builtin_fields"]}["voltage"], "전압(V)")

        # true/false 축약형으로 다시 표시
        st, _, res2 = self.put_fields({"builtin": {"next_inspection": True, "last_inspected": True, "voltage": {"label": "전압"}}})
        self.assertEqual(st, 200, res2)
        vis2 = {f["key"]: f["visible"] for f in res2["builtin_fields"]}
        self.assertTrue(vis2["next_inspection"])
        self.assertTrue(vis2["last_inspected"])
        self.assertEqual({f["key"]: f["label"] for f in res2["builtin_fields"]}["voltage"], "전압")
        # 일부만 보내면 나머지 설정은 유지된다
        self.assertTrue({f["key"]: f["visible"] for f in res2["builtin_fields"]}["location"])

    def test_dashboard_alerts_when_next_inspection_hidden(self):
        st, _, d0 = self.get("/api/dashboard")
        self.assertEqual(st, 200)
        self.assertEqual(d0["alert"]["total"], 2)
        self.assertEqual(d0["alert"]["overdue"], 2)
        self.assertEqual(d0["upcoming"]["total"], 2)
        self.assertEqual({a["name"] for a in d0["alert"]["items"]}, {"서브판넬 SDP-1B", "서브판넬 SDP-2A"})

        # 최근 점검일만 숨겨도 대시보드 날짜 집계는 그대로
        st, _, _ = self.put_fields({"builtin": {"last_inspected": False}})
        self.assertEqual(st, 200)
        d1 = self.get("/api/dashboard")[2]
        self.assertEqual(d1["alert"]["total"], 2)
        self.assertEqual(d1["upcoming"]["total"], 2)

        # 차기 점검일을 숨기면 날짜 기준 경고(기한경과·임박)는 집계하지 않는다
        st, _, _ = self.put_fields({"builtin": {"next_inspection": False}})
        self.assertEqual(st, 200)
        d2 = self.get("/api/dashboard")[2]
        self.assertEqual(d2["alert"]["total"], 1)
        self.assertEqual(d2["alert"]["overdue"], 0)
        self.assertEqual(d2["upcoming"]["total"], 0)
        self.assertEqual([a["name"] for a in d2["alert"]["items"]], ["서브판넬 SDP-1B"])
        item = d2["alert"]["items"][0]
        self.assertEqual(item["reasons"], ["점검필요"])
        self.assertIsNone(item["days"])
        self.assertEqual(item["next_inspection"], "")

        # 상태가 고장/점검필요인 설비는 차기 점검일이 숨겨져도 계속 경고된다
        st, _, bad = self.post("/api/equipment", {"name": "고장 설비", "code": "BAD-9", "status": "고장",
                                                  "next_inspection": "2020-01-01"})
        self.assertEqual(st, 201, bad)
        d3 = self.get("/api/dashboard")[2]
        self.assertEqual(d3["alert"]["total"], 2)
        self.assertEqual(d3["alert"]["overdue"], 0)
        self.assertEqual(d3["upcoming"]["total"], 0)
        names_reasons = {a["name"]: a["reasons"] for a in d3["alert"]["items"]}
        self.assertEqual(names_reasons["고장 설비"], ["고장"])

        # 다시 표시하면 날짜 기준 경고가 돌아온다 (SDP-1B, SDP-2A 기한경과 + 고장 설비 기한경과)
        st, _, _ = self.put_fields({"builtin": {"next_inspection": True}})
        self.assertEqual(st, 200)
        d4 = self.get("/api/dashboard")[2]
        self.assertEqual(d4["alert"]["total"], 3)
        self.assertEqual(d4["alert"]["overdue"], 3)
        self.assertEqual(d4["upcoming"]["total"], 2)

    def test_custom_fields_add_rename_delete_and_validation(self):
        res = self.add_custom([
            {"label": "제조사", "type": "text"},
            {"label": "설치연도", "type": "number"},
            {"label": "절연저항", "type": "number"},
            {"label": "전압등급", "type": "select", "options": ["22.9kV", "380/220V", " 22.9kV ", "110V"]},
        ])
        custom = res["custom_fields"]
        self.assertEqual([c["label"] for c in custom], ["제조사", "설치연도", "절연저항", "전압등급"])
        for c in custom:
            self.assertTrue(c["key"].startswith("cf_"))
            self.assertTrue(c["custom"])
            self.assertTrue(c["visible"])
        self.assertEqual(custom[0]["type"], "text")
        self.assertEqual(custom[1]["type"], "number")
        self.assertEqual(custom[3]["type"], "select")
        self.assertEqual(custom[3]["options"], ["22.9kV", "380/220V", "110V"])   # 공백 정리·중복 제거
        self.assertEqual(custom[3]["type_label"], "선택목록")

        # ---- 검증 오류 400 ----
        info = self.get_fields()
        cur = [{"key": c["key"], "label": c["label"], "type": c["type"], "options": c["options"], "visible": c["visible"]} for c in custom]
        for bad in (
            {"custom": cur + [{"label": "제조사", "type": "text"}]},                    # 중복 이름
            {"custom": cur + [{"label": "전압", "type": "text"}]},                     # 기본 항목 이름과 충돌
            {"custom": cur + [{"label": "최근점검일", "type": "text"}]},               # 기본 머리글과 충돌
            {"custom": cur + [{"label": "설비명", "type": "text"}]},                   # 핵심 항목 이름과 충돌
            {"custom": cur + [{"label": "", "type": "text"}]},                        # 빈 이름
            {"custom": cur + [{"label": "가" * 41, "type": "text"}]},                  # 이름 길이
            {"custom": cur + [{"label": "새항목", "type": "unknown"}]},                 # 잘못된 형식
            {"custom": cur + [{"label": "새선택", "type": "select", "options": []}]},  # 선택목록 비어 있음
            {"custom": cur + [{"label": "새항목", "type": "text", "key": "bad key!"}]},
            {"custom": "not-a-list"},
            {"builtin": {"unknown_field": True}},
            {"builtin": {"location": {"label": "전압"}}},                                  # 기본 항목 이름 중복
            {"builtin": {"voltage": {"label": "설비명"}}},                                # 핵심 항목 이름과 충돌
            {"builtin": {"location": {"label": ""}}},
        ):
            st, _, err = self.put_fields(bad)
            self.assertEqual(st, 400, (bad, err))
            self.assertIn("error", err)
        # 거부된 요청은 기존 설정을 바꾸지 않는다
        after_bad = self.get_fields()
        self.assertEqual(len(after_bad["custom_fields"]), 4)

        # ---- 이름 수정 · 표시/숨김 ----
        payload = self.payload_from(info)
        payload["custom"][0]["label"] = "제조사명"
        payload["custom"][1]["visible"] = False
        payload["builtin"]["capacity"]["label"] = "정격용량"
        st, _, ren = self.put_fields(payload)
        self.assertEqual(st, 200, ren)
        cmap = {c["key"]: c for c in ren["custom_fields"]}
        c0 = custom[0]["key"]
        c1 = custom[1]["key"]
        self.assertEqual(cmap[c0]["label"], "제조사명")
        self.assertFalse(cmap[c1]["visible"])
        self.assertEqual({f["key"]: f["label"] for f in ren["builtin_fields"]}["capacity"], "정격용량")

        # ---- 설비에 값 넣기 ----
        st, _, eq = self.post("/api/equipment", {"name": "항목 삭제 시험 설비", "code": "DEL-1", "category": "변압기",
                                                   "custom_fields": {c["key"]: "값%d" % i for i, c in enumerate(custom)}})
        self.assertEqual(st, 201, eq)
        self.assertEqual(eq["custom_fields"][c0], "값0")

        # ---- 삭제: 설정에서 빠지고 설비 값도 정리된다 ----
        payload2 = self.payload_from(ren)
        payload2["custom"] = [c for c in payload2["custom"] if c["key"] != c0]
        st, _, dele = self.put_fields(payload2)
        self.assertEqual(st, 200, dele)
        self.assertEqual([c["key"] for c in dele["custom_fields"]], [custom[1]["key"], custom[2]["key"], custom[3]["key"]])
        eq_after = self.equip_by_code("DEL-1")
        self.assertNotIn(c0, eq_after["custom_fields"])
        self.assertIn(custom[2]["key"], eq_after["custom_fields"])

        # ---- 재시작 후 유지 ----
        self.assertEqual(self._restart_server(), 0)
        info2 = self.get_fields()
        self.assertEqual([c["label"] for c in info2["custom_fields"]], ["설치연도", "절연저항", "전압등급"])
        self.assertEqual({c["key"]: c["visible"] for c in info2["custom_fields"]}[c1], False)
        self.assertEqual({f["key"]: f["label"] for f in info2["builtin_fields"]}["capacity"], "정격용량")

    def test_equipment_crud_and_search_custom_fields(self):
        res = self.add_custom([{"label": "제조사", "type": "text"}, {"label": "설치연도", "type": "number"}])
        k1, k2 = [c["key"] for c in res["custom_fields"]]
        st, _, eq = self.post("/api/equipment", {"name": "사용자항목 설비", "code": "CF-1", "category": "변압기",
                                                   "custom_fields": {k1: "한국전기", k2: "2021"}})
        self.assertEqual(st, 201, eq)
        self.assertEqual(eq["custom_fields"], {k1: "한국전기", k2: "2021"})

        st, _, detail = self.get("/api/equipment/%d" % eq["id"])
        self.assertEqual(st, 200)
        self.assertEqual(detail["custom_fields"], {k1: "한국전기", k2: "2021"})

        # PUT: 보낸 키만 갱신·빈 값은 제거, 안 보낸 키는 유지
        st, _, upd = self.put("/api/equipment/%d" % eq["id"], {"custom_fields": {k2: "2022"}})
        self.assertEqual(st, 200, upd)
        self.assertEqual(upd["custom_fields"], {k1: "한국전기", k2: "2022"})
        st, _, upd2 = self.put("/api/equipment/%d" % eq["id"], {"custom_fields": {k1: ""}})
        self.assertEqual(st, 200, upd2)
        self.assertEqual(upd2["custom_fields"], {k2: "2022"})
        st, _, upd3 = self.put("/api/equipment/%d" % eq["id"], {"notes": "항목 안 보냄"})
        self.assertEqual(st, 200, upd3)
        self.assertEqual(upd3["custom_fields"], {k2: "2022"})

        # 잘못된 custom_fields 는 400
        st, _, err = self.post("/api/equipment", {"name": "나쁜 항목", "custom_fields": ["a"]})
        self.assertEqual(st, 400, err)
        self.assertIn("custom_fields", err["error"])
        st, _, err = self.post("/api/equipment", {"name": "나쁜 키", "custom_fields": {"bad key!": "x"}})
        self.assertEqual(st, 400, err)

        # 검색: 사용자 항목 값으로도 찾는다 (서버 q 검색)
        st, _, found = self.get("/api/equipment?q=" + urllib.parse.quote("한국전기"))
        self.assertEqual(st, 200)
        self.assertEqual([e["name"] for e in found], [])
        st, _, upd4 = self.put("/api/equipment/%d" % eq["id"], {"custom_fields": {k1: "한국전기"}})
        self.assertEqual(st, 200, upd4)
        st, _, found = self.get("/api/equipment?q=" + urllib.parse.quote("한국전기"))
        self.assertEqual(st, 200)
        self.assertEqual([e["name"] for e in found], ["사용자항목 설비"])
        st, _, found2 = self.get("/api/equipment?q=2022")
        self.assertEqual([e["name"] for e in found2], ["사용자항목 설비"])

        # 숨긴 기본 항목은 요청에 없어도 기존 값이 유지된다
        st, _, _ = self.put_fields({"builtin": {"location": False}})
        self.assertEqual(st, 200)
        st, _, e2 = self.post("/api/equipment", {"name": "위치 숨김 설비", "location": "지하 1층", "code": "HID-1"})
        self.assertEqual(st, 201)
        st, _, e3 = self.put("/api/equipment/%d" % e2["id"], {"name": "위치 숨김 설비 수정"})
        self.assertEqual(st, 200)
        self.assertEqual(e3["location"], "지하 1층")

    def test_csv_template_export_import_respect_visibility_and_custom(self):
        res = self.add_custom([
            {"label": "제조사", "type": "text"},
            {"label": "설치연도", "type": "number"},
            {"label": "절연저항", "type": "number"},
            {"label": "전압등급", "type": "select", "options": ["22.9kV", "380/220V"]},
            {"label": "설치일", "type": "date"},
        ])
        keys = [c["key"] for c in res["custom_fields"]]
        # 최근 점검일·차기 점검일·비고 숨김
        st, _, _ = self.put_fields({"builtin": {"last_inspected": False, "next_inspection": False, "notes": False}})
        self.assertEqual(st, 200)

        # ---- 표준 양식 ----
        st, h, raw = self.get("/api/import/template?type=equipment", expect_json=False)
        self.assertEqual(st, 200)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        expected_header = ["설비코드", "설비명", "구분", "상위설비코드", "설치위치", "전압", "용량", "정격전류", "상태",
                           "제조사", "설치연도", "절연저항", "전압등급", "설치일"]
        self.assertEqual(rows[0], expected_header)
        for hidden in ("최근점검일", "차기점검일", "비고"):
            self.assertNotIn(hidden, rows[0])
        for r in rows[1:]:
            self.assertEqual(len(r), len(expected_header))
        self.assertTrue(any(r[3] for r in rows[1:]))   # 상위설비코드 예시

        # ---- 내보내기 CSV ----
        st, h, raw = self.get("/api/export/csv?type=equipment", expect_json=False)
        self.assertEqual(st, 200)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        expected_export = ["번호", "설비명", "코드", "구분", "상위 설비", "설치 위치", "전압", "용량", "정격전류", "상태",
                           "제조사", "설치연도", "절연저항", "전압등급", "설치일"]
        self.assertEqual(rows[0], expected_export)
        for hidden in ("최근 점검일", "차기 점검일", "비고"):
            self.assertNotIn(hidden, rows[0])
        self.assertEqual(len(rows) - 1, 12)
        for r in rows[1:]:
            self.assertEqual(len(r), len(expected_export))

        # ---- 설비에 사용자 항목 값 저장 ----
        st, _, eq1 = self.post("/api/equipment", {"name": "CSV 대상 설비", "code": "CSV-1", "category": "변압기",
                                                    "location": "본관", "custom_fields": {keys[0]: "한국전기", keys[1]: "2021",
                                                                                     keys[3]: "22.9kV", keys[4]: "2026-01-05"}})
        self.assertEqual(st, 201, eq1)
        st, _, raw = self.get("/api/export/csv?type=equipment", expect_json=False)
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        row = [r for r in rows if len(r) > 2 and r[2] == "CSV-1"][0]
        self.assertEqual(row[10:15], ["한국전기", "2021", "", "22.9kV", "2026-01-05"])

        # ---- 양식 머리글로 가져오기 (사용자 항목 포함) ----
        header = ",".join(expected_header)
        csv_text = (header + "\n"
                    + "IMP-1,가져온 설비,변압기,,지하 1층,380V,500kVA,100A,정상,대한전기,2020,150.5,380/220V,2026.03.02\n"
                    + "IMP-2,경고 설비,변압기,,2층,,,,정상,,,,,\n"
                    + "TOTAL-BAD,숫자 오류 설비,변압기,,2층,,,,정상,제조회사,이십,,,\n"
                    + "DATE-BAD,날짜 오류 설비,변압기,,2층,,,,정상,,,,,2026-13-40\n"
                    + "SEL-WARN,선택 경고 설비,변압기,,2층,,,,정상,제조회사,2020,,기타등급,\n")
        st, _, prev = self.import_csv("equipment", csv_text, dry_run=True)
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["to_insert"], 1 + 1 + 1)          # IMP-1, IMP-2, SEL-WARN
        self.assertEqual(prev["error_count"], 2, prev["errors"])
        err_text = " / ".join(e["message"] for e in prev["errors"])
        self.assertIn("설치연도", err_text)
        self.assertIn("설치일", err_text)
        self.assertTrue(any("선택목록" in w["message"] for w in prev["warnings"]), prev["warnings"])

        st, _, done = self.import_csv("equipment", csv_text, dry_run=False)
        self.assertEqual(st, 200, done)
        self.assertEqual(done["inserted"], 3)
        self.assertEqual(done["error_count"], 2)
        imp1 = self.equip_by_code("IMP-1")
        self.assertEqual(imp1["custom_fields"][keys[0]], "대한전기")
        self.assertEqual(imp1["custom_fields"][keys[1]], "2020")
        self.assertEqual(imp1["custom_fields"][keys[2]], "150.5")
        self.assertEqual(imp1["custom_fields"][keys[3]], "380/220V")
        self.assertEqual(imp1["custom_fields"][keys[4]], "2026-03-02")   # 날짜 정규화
        self.assertEqual(imp1["location"], "지하 1층")

        # 업서트: 빈 사용자 항목 칸은 기존 값 유지
        csv_up = header + "\nIMP-1,가져온 설비 수정,변압기,,별관,,,,점검필요,,,,,\n"
        st, _, up = self.import_csv("equipment", csv_up, mode="upsert", dry_run=False)
        self.assertEqual(st, 200, up)
        imp1b = self.equip_by_code("IMP-1")
        self.assertEqual(imp1b["name"], "가져온 설비 수정")
        self.assertEqual(imp1b["custom_fields"][keys[0]], "대한전기")
        self.assertEqual(imp1b["custom_fields"][keys[4]], "2026-03-02")
        self.assertEqual(imp1b["notes"], "")   # 숨김 항목은 반영되지 않음

        # 숨긴 기본 항목이 들어 있는 옛 양식 CSV: 숨긴 칸은 무시되고 기존 값이 유지된다
        old_header = "설비코드,설비명,구분,상위설비코드,설치위치,전압,용량,정격전류,상태,최근점검일,차기점검일,비고"
        before = self.equip_by_code("TR-01")
        old_csv = old_header + "\nTR-01,변압기 TR-01,변압기,,본관 지하 1층 변전실,,,,정상,2030-01-01,2031-01-01,숨긴비고\n"
        st, _, old_res = self.import_csv("equipment", old_csv, mode="upsert", dry_run=False)
        self.assertEqual(st, 200, old_res)
        after = self.equip_by_code("TR-01")
        self.assertEqual(after["last_inspected"], before["last_inspected"])
        self.assertEqual(after["next_inspection"], before["next_inspection"])
        self.assertEqual(after["notes"], before["notes"])

        # 다시 표시하면 양식·내보내기 머리글에 돌아온다
        st, _, _ = self.put_fields({"builtin": {"last_inspected": True, "next_inspection": True, "notes": True}})
        self.assertEqual(st, 200)
        st, _, raw = self.get("/api/import/template?type=equipment", expect_json=False)
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertIn("최근점검일", rows[0])
        self.assertIn("차기점검일", rows[0])
        self.assertEqual(rows[0][-1], "비고")
        st, _, raw = self.get("/api/export/csv?type=equipment", expect_json=False)
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertIn("최근 점검일", rows[0])
        self.assertIn("차기 점검일", rows[0])
        self.assertEqual(rows[0][-1], "비고")

    def test_custom_field_label_used_in_renamed_builtin_csv(self):
        # 기본 항목 이름을 바꾸면 양식·내보내기 머리글에도 바뀐 이름이 쓰이고, 가져오기도 인식한다
        st, _, _ = self.put_fields({"builtin": {"voltage": {"label": "전압(V)"}}})
        self.assertEqual(st, 200)
        st, _, raw = self.get("/api/import/template?type=equipment", expect_json=False)
        header = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))[0]
        self.assertIn("전압(V)", header)
        self.assertNotIn("전압", header)
        self.assertIn("설치위치", header)   # 이름은 그대로, 머리글만 바뀜
        st, _, raw = self.get("/api/export/csv?type=equipment", expect_json=False)
        header2 = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))[0]
        self.assertIn("전압(V)", header2)
        # 바뀐 머리글과 예전 기본 머리글 모두 인식
        csv_new = ",".join(header) + "\nLBL-1,이름 바뀐 설비,변압기,,1층,380V,,,정상,,,\n"
        st, _, prev = self.import_csv("equipment", csv_new, dry_run=False)
        self.assertEqual(st, 200, prev)
        e = self.equip_by_code("LBL-1")
        self.assertEqual(e["voltage"], "380V")
        csv_old = EQ_HEADER + "\nLBL-2,예전 머리글 설비,변압기,,1층,220V,,,정상,,,\n"
        st, _, prev2 = self.import_csv("equipment", csv_old, dry_run=False)
        self.assertEqual(st, 200, prev2)
        self.assertEqual(self.equip_by_code("LBL-2")["voltage"], "220V")

    def test_equipment_fields_can_also_be_updated_via_settings(self):
        info = self.get_fields()
        payload = self.payload_from(info, builtin_overrides={"notes": {"visible": False, "label": "비고"}})
        st, _, res = self.put("/api/settings", {"equipment_fields": payload})
        self.assertEqual(st, 200, res)
        self.assertFalse({f["key"]: f["visible"] for f in self.get_fields()["builtin_fields"]}["notes"])
        # 잘못된 설정은 /api/settings 로도 거부
        bad = self.payload_from(self.get_fields())
        bad["builtin"]["unknown"] = True
        st, _, err = self.put("/api/settings", {"equipment_fields": bad})
        self.assertEqual(st, 400, err)


class TestFieldsEditLock(FieldsTestCase):
    def test_edit_lock_protects_fields_modification(self):
        st, _, res = self.put("/api/settings", {"edit_password": "field-pw"})
        self.assertEqual(st, 200, res)
        token = res["token"]
        self.assertTrue(token)
        before = self.get_fields()

        # GET /api/fields 는 토큰 없이 열림
        st, _, info = self.get("/api/fields")
        self.assertEqual(st, 200)
        self.assertEqual(len(info["builtin_fields"]), 7)

        # PUT /api/fields 는 토큰 없으면 401
        st, _, err = self.put_fields({"builtin": {"notes": False}})
        self.assertEqual(st, 401, err)
        self.assertTrue(err.get("edit_lock_enabled"))
        self.assertIn("편집 잠금", err["error"])
        st, _, err = self.put_fields({"builtin": {"notes": False}}, token="wrong-token")
        self.assertEqual(st, 401)
        # /api/settings 로 우회해도 401
        st, _, err = self.put("/api/settings", {"equipment_fields": self.payload_from(before)})
        self.assertEqual(st, 401)
        # 차단 중에는 설정이 바뀌지 않는다
        self.assertEqual(self.get_fields()["builtin_fields"], before["builtin_fields"])

        # 올바른 토큰이면 허용
        st, _, ok = self.put_fields({"builtin": {"notes": False}}, token=token)
        self.assertEqual(st, 200, ok)
        self.assertFalse({f["key"]: f["visible"] for f in ok["builtin_fields"]}["notes"])

        # 편집 잠금이 켜진 채 서버를 재시작해도 토큰 없이는 401
        self.assertEqual(self._restart_server(), 0)
        st, _, err = self.put_fields({"builtin": {"notes": True}})
        self.assertEqual(st, 401)
        st, _, err = self.put_fields({"builtin": {"notes": True}}, token=token)
        self.assertEqual(st, 401)   # 메모리 토큰 소멸


class TestDbMigrationAndStatic(FieldsTestCase):
    def test_db_migration_adds_custom_fields_column(self):
        # 서버를 멈추고 custom_fields 열이 없는 v1.2 이전 스키마 DB 로 교체
        self._stop_server()
        for suffix in ("", "-wal", "-shm"):
            p = self.db_path + suffix
            if os.path.exists(p):
                os.remove(p)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        con = sqlite3.connect(self.db_path)
        try:
            con.executescript(
                """
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta (key, value) VALUES ('seeded', '2026-01-01 00:00:00');
                CREATE TABLE equipment (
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
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                INSERT INTO equipment (name, code, category, notes, status)
                    VALUES ('구버전 설비', 'LEGACY-1', '변압기', '마이그레이션 확인', '정상');
                """
            )
            con.commit()
        finally:
            con.close()

        self._start_server()
        con = sqlite3.connect(self.db_path)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(equipment)").fetchall()]
            self.assertIn("custom_fields", cols)
            row = con.execute("SELECT custom_fields FROM equipment WHERE code='LEGACY-1'").fetchone()
            self.assertEqual(row[0], "{}")
        finally:
            con.close()

        st, _, items = self.get("/api/equipment")
        self.assertEqual(st, 200)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "구버전 설비")
        self.assertEqual(items[0]["custom_fields"], {})

        # 사용자 항목을 추가하고 구버전 DB 설비에도 값을 저장할 수 있다
        res = self.add_custom([{"label": "제조사", "type": "text"}])
        key = res["custom_fields"][0]["key"]
        st, _, upd = self.put("/api/equipment/%d" % items[0]["id"], {"custom_fields": {key: "한국전기"}})
        self.assertEqual(st, 200, upd)
        self.assertEqual(upd["custom_fields"], {key: "한국전기"})
        self.assertEqual(self.get_fields()["custom_fields"][0]["label"], "제조사")

    def test_static_v13_frontend_and_background_scripts(self):
        # 상단 툴바 📋 항목 설정 버튼과 모달 관련 코드
        st, _, html_raw = self.get("/", expect_json=False)
        html = html_raw.decode("utf-8")
        for needle in ("항목 설정", 'id="fieldMgrBtn"', 'id="equipTableHead"', "v1.3.0"):
            self.assertIn(needle, html, needle)
        bundle = ""
        for p in CSS_JS_MODULES:
            st, _, raw = self.get(p, expect_json=False)
            self.assertEqual(st, 200, p)
            bundle += raw.decode("utf-8") + "\n"
        for needle in ("/api/fields", "openFieldModal", "renderFieldModal", "새 항목 추가", "data-field-toggle",
                       "data-field-rename", "data-field-delete", "custom_fields", "visibleCustomFields",
                       "equipmentImportColumns", "eqFieldCfgBtn", "treeColumns"):
            self.assertIn(needle, bundle, needle)
        st, _, css_raw = self.get("/static/css/style.css", expect_json=False)
        css = css_raw.decode("utf-8")
        for needle in (".fld-item{", ".fld-toggle{", ".fld-add-grid{", ".eq-field-tools{"):
            self.assertIn(needle, css, needle)

        # 배경 실행(VBS) · 서버 종료(BAT) · 서버 시작(BAT): 순수 ASCII + CRLF
        for fname in ("배경실행.vbs", "서버종료.bat", "서버시작.bat"):
            path = os.path.join(BASE_DIR, fname)
            self.assertTrue(os.path.isfile(path), fname)
            data = open(path, "rb").read()
            self.assertTrue(all(b < 128 for b in data), fname + " must be pure ASCII")
            self.assertIn(b"\r\n", data, fname)
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""), fname + " must be CRLF")
        with open(os.path.join(BASE_DIR, "배경실행.vbs"), "r", encoding="ascii") as f:
            vbs = f.read()
        self.assertIn("WScript.Shell", vbs)
        self.assertIn("python\\python.exe", vbs)
        self.assertIn("server.py --open", vbs)
        self.assertIn(", 0, False", vbs)
        self.assertIn("GetParentFolderName(WScript.ScriptFullName)", vbs)
        self.assertIn("py -3 server.py --open", vbs)
        with open(os.path.join(BASE_DIR, "서버종료.bat"), "r", encoding="ascii") as f:
            stop_bat = f.read()
        self.assertIn("data\\server.pid", stop_bat)
        self.assertIn("taskkill /PID", stop_bat)
        self.assertIn("pause", stop_bat)
        with open(os.path.join(BASE_DIR, "서버시작.bat"), "r", encoding="ascii") as f:
            start_bat = f.read()
        self.assertIn("python\\python.exe", start_bat)
        self.assertIn("v1.3.0", start_bat)

        # JS 문법 검사 (esprima 가 있으면)
        try:
            import esprima
        except Exception:
            esprima = None
        if esprima is not None:
            for p in CSS_JS_MODULES:
                with open(os.path.join(BASE_DIR, p.lstrip("/")), "r", encoding="utf-8") as f:
                    try:
                        esprima.parseScript(f.read())
                    except Exception as e:
                        self.fail("%s JS syntax error: %s" % (p, e))

    def test_server_writes_and_removes_pid_file(self):
        pid_path = os.path.join(os.path.dirname(self.db_path), "server.pid")
        wait_until(lambda: os.path.isfile(pid_path), timeout=5, msg="server.pid written")
        with open(pid_path, "r", encoding="ascii") as f:
            self.assertEqual(f.read().strip(), str(self.proc.pid))

        rc = self._stop_server()
        self.assertIn(rc, (0, -2, 2))
        self.assertFalse(os.path.exists(pid_path), "server.pid should be removed on clean shutdown")

        self._start_server()
        wait_until(lambda: os.path.isfile(pid_path), timeout=5, msg="server.pid rewritten")
        with open(pid_path, "r", encoding="ascii") as f:
            self.assertEqual(f.read().strip(), str(self.proc.pid))
        # 재시작 후에도 정상 동작
        st, _, ping = self.get("/api/ping")
        self.assertEqual(st, 200)
        self.assertEqual(ping["version"], "1.3.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
