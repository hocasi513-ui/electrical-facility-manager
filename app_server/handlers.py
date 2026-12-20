# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — HTTP 서버(라우팅·정적 파일) + 실행 진입점
--------------------------------------------------------------------
- FacilityHTTPServer: ThreadingHTTPServer + store/auth 참조
- Handler: /api/* JSON 라우팅, /static/css·/static/js 정적 파일 제공
  (경로 이탈 차단 + text/css·application/javascript MIME 고정), 다운로드,
  편집 잠금 검사(X-Edit-Token), v1.2 /api/categories
- main(): CLI 인자(--host/--port/--db/--settings/--open/--no-seed) 처리
"""

from __future__ import annotations

import argparse
import errno
import json
import mimetypes
import os
import platform
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .auth import EditAuth
from .backup import BackupManager
from .common import ApiError, csv_bytes, get_lan_ips, now_str, parse_bool, today_str
from .config import (
    APP_NAME,
    APP_VERSION,
    AUTH_EXEMPT_PATHS,
    DEFAULT_BACKUP_INTERVAL_MIN,
    DEFAULT_BACKUP_KEEP,
    DEFAULT_DB_PATH,
    EDIT_LOCKED_MESSAGE,
    EDIT_TOKEN_TTL_SECONDS,
    STATIC_DIR,
    STATIC_MIME_TYPES,
)
from .db import Database, FacilityStore


class FacilityHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, store, auth=None):
        self.store = store
        self.db = store.db
        self.auth = auth
        self.started_at = time.time()
        super().__init__(addr, handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "ElectricalFacilityManager/" + APP_VERSION
    protocol_version = "HTTP/1.1"

    # ---- 응답 도우미 ----
    def _send_bytes(self, status, body, content_type, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status, obj, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send_bytes(status, body, "application/json; charset=utf-8", headers)

    def _send_download(self, data, content_type, filename):
        ext = os.path.splitext(filename)[1] or ".bin"
        quoted = urllib.parse.quote(filename)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Disposition",
            "attachment; filename=\"download%s\"; filename*=UTF-8''%s" % (ext, quoted),
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self, required=False):
        self._body_consumed = True
        length_raw = self.headers.get("Content-Length")
        if length_raw is None:
            if required:
                raise ApiError(400, "요청 본문(JSON)이 없습니다.")
            return {}
        try:
            length = int(length_raw)
        except ValueError:
            raise ApiError(400, "Content-Length 헤더가 잘못되었습니다.")
        if length <= 0:
            return {}
        limit = getattr(self, "_max_body_bytes", None) or (2 * 1024 * 1024)
        if length > limit:
            raise ApiError(413, "요청 내용이 너무 큽니다.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "요청 본문(JSON)을 해석할 수 없습니다.")
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ApiError(400, "요청 본문은 JSON 객체여야 합니다.")
        return data

    def log_message(self, fmt, *args):
        sys.stdout.write("[%s] %s - %s\n" % (datetime.now().strftime("%H:%M:%S"), self.address_string(), fmt % args))
        try:
            sys.stdout.flush()
        except Exception:
            pass

    # ---- 프로토콜 ----
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_OPTIONS(self):
        self._send_bytes(204, b"", "text/plain", {"Allow": "GET, POST, PUT, DELETE, OPTIONS"})

    def _dispatch(self, method):
        self._body_consumed = False
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if len(path) > 1 and path.endswith("/"):
            path = path.rstrip("/")
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        query = {k: v[-1] for k, v in qs.items()}
        try:
            self._check_edit_lock(method, path)
            self._route(method, path, query)
        except ApiError as e:
            if self.command in ("POST", "PUT") and not getattr(self, "_body_consumed", False):
                # 본문을 읽지 않고 오류를 보낸 경우 잔여 데이터로 keep-alive 연결이 꼬이지 않게 닫는다
                self.close_connection = True
            payload = {"error": e.message}
            payload.update(e.extra)
            try:
                self._send_json(e.status, payload)
            except (BrokenPipeError, ConnectionResetError):
                pass
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._send_json(500, {"error": "서버 내부 오류가 발생했습니다. 서버 콘솔의 로그를 확인해 주세요."})
            except Exception:
                pass

    # ---- 편집 잠금 검사 ----
    def _check_edit_lock(self, method, path):
        if method not in ("POST", "PUT", "DELETE"):
            return
        if path in AUTH_EXEMPT_PATHS:
            return
        auth = getattr(self.server, "auth", None)
        if auth is None or not auth.enabled():
            return
        token = (self.headers.get("X-Edit-Token") or "").strip()
        if auth.verify_token(token):
            return
        raise ApiError(401, EDIT_LOCKED_MESSAGE, {"edit_lock_enabled": True})

    # ---- 라우팅 ----
    def _route(self, method, path, query):
        store = self.server.store
        segs = [urllib.parse.unquote(s) for s in path.split("/") if s]

        if method == "GET":
            if path in ("/", "/index.html"):
                return self._serve_index()
            if path == "/favicon.ico":
                return self._send_bytes(200, b"", "image/x-icon")
            # 정적 파일: /static/css/style.css, /static/js/app.js (표준)
            #           /css/style.css, /js/app.js (짧은 별칭 경로)
            if len(segs) >= 2 and segs[0] == "static":
                return self._serve_static("/".join(segs[1:]))
            if len(segs) >= 2 and segs[0] in ("css", "js"):
                return self._serve_static("/".join(segs))

        if not segs or segs[0] != "api" or len(segs) < 2:
            raise ApiError(404, "찾을 수 없는 주소입니다.")

        res = segs[1]
        rest = segs[2:]

        # ---------- GET ----------
        if method == "GET":
            if res == "ping":
                return self._send_json(200, {"ok": True, "app": APP_NAME, "version": APP_VERSION, "time": now_str()})
            if res == "server-info":
                return self._send_json(200, self._server_info())
            if res == "auth" and len(rest) == 1 and rest[0] == "status":
                return self._handle_auth_status()
            if res == "import" and len(rest) == 1 and rest[0] == "template":
                typ = query.get("type", "equipment")
                data, filename = store.import_template(typ)
                return self._send_download(data, "text/csv; charset=utf-8", filename)
            if res == "categories" and len(rest) == 0:
                return self._send_json(200, store.categories_info())
            if res == "fields" and len(rest) == 0:
                return self._send_json(200, store.fields_info())
            if res == "dashboard":
                return self._send_json(200, store.dashboard())
            if res == "equipment":
                if len(rest) == 0:
                    return self._send_json(200, store.list_equipment(
                        q=query.get("q", ""), category=query.get("category", ""),
                        status=query.get("status", ""), parent_id=query.get("parent_id")))
                if len(rest) == 1 and rest[0].isdigit():
                    return self._send_json(200, store.get_equipment_detail(int(rest[0])))
            if res == "parts":
                if len(rest) == 0:
                    return self._send_json(200, store.list_parts(
                        q=query.get("q", ""), equipment_id=query.get("equipment_id"),
                        low_only=query.get("low_stock", query.get("low_only", ""))))
                if len(rest) == 1 and rest[0].isdigit():
                    return self._send_json(200, store.get_part(int(rest[0])))
            if res == "logs":
                if len(rest) == 0:
                    return self._send_json(200, store.list_logs(
                        equipment_id=query.get("equipment_id"), work_type=query.get("work_type", ""),
                        q=query.get("q", ""), limit=query.get("limit")))
                if len(rest) == 1 and rest[0].isdigit():
                    return self._send_json(200, store.get_log(int(rest[0])))
            if res == "settings" and len(rest) == 0:
                return self._send_json(200, store.backup_manager.public_settings())
            if res == "export" and len(rest) == 1 and rest[0] == "csv":
                typ = query.get("type", "equipment")
                header, rows, filename = store.csv_payload(typ)
                return self._send_download(csv_bytes(header, rows), "text/csv; charset=utf-8", filename)
            if res == "backup" and len(rest) == 0:
                return self._handle_backup_download(query)

        # ---------- POST ----------
        if method == "POST":
            if res == "auth" and len(rest) == 1 and rest[0] == "unlock":
                return self._handle_auth_unlock()
            if res == "auth" and len(rest) == 1 and rest[0] == "lock":
                return self._handle_auth_lock()
            if res == "import" and len(rest) == 1 and rest[0] == "csv":
                self._max_body_bytes = 10 * 1024 * 1024
                try:
                    data = self._read_json(required=True)
                finally:
                    self._max_body_bytes = None
                return self._send_json(200, store.import_csv(data))
            if res == "equipment" and len(rest) == 0:
                data = self._read_json(required=True)
                return self._send_json(201, store.create_equipment(data))
            if res == "parts" and len(rest) == 0:
                data = self._read_json(required=True)
                return self._send_json(201, store.create_part(data))
            if res == "parts" and len(rest) == 2 and rest[0].isdigit() and rest[1] == "adjust":
                data = self._read_json(required=True)
                return self._send_json(200, store.adjust_part(int(rest[0]), data))
            if res == "logs" and len(rest) == 0:
                data = self._read_json(required=True)
                return self._send_json(201, store.create_log(data))
            if res == "sample" and len(rest) == 1 and rest[0] == "clear":
                data = self._read_json(required=False)
                return self._send_json(200, store.clear_sample(data))
            if res == "sample" and len(rest) == 1 and rest[0] == "load":
                self._read_json(required=False)  # 요청 본문 소비(keep-alive 연결 유지)
                return self._send_json(200, store.load_sample())
            if res == "backup" and len(rest) == 1 and rest[0] == "now":
                self._read_json(required=False)  # 요청 본문 소비(keep-alive 연결 유지)
                mgr = store.backup_manager
                result = mgr.backup_now()
                if result.get("status") != "ok":
                    raise ApiError(502, result.get("message", "백업에 실패했습니다."), {"last_backup": result})
                return self._send_json(200, {"ok": True, "last_backup": result, "settings": mgr.public_settings()})

        # ---------- PUT ----------
        if method == "PUT":
            if res == "categories" and len(rest) == 0:
                data = self._read_json(required=True)
                return self._send_json(200, store.update_categories(data))
            if res == "fields" and len(rest) == 0:
                data = self._read_json(required=True)
                return self._send_json(200, store.update_fields(data))
            if res == "equipment" and len(rest) == 1 and rest[0].isdigit():
                data = self._read_json(required=True)
                return self._send_json(200, store.update_equipment(int(rest[0]), data))
            if res == "parts" and len(rest) == 1 and rest[0].isdigit():
                data = self._read_json(required=True)
                return self._send_json(200, store.update_part(int(rest[0]), data))
            if res == "settings" and len(rest) == 0:
                data = self._read_json(required=True)
                mgr = store.backup_manager
                before_hash = (mgr.settings.get("edit_password_hash") or "").strip()
                resp = dict(mgr.update_settings(data))
                after_hash = (mgr.settings.get("edit_password_hash") or "").strip()
                auth = getattr(self.server, "auth", None)
                if auth is not None and before_hash != after_hash:
                    # 비밀번호 설정·변경·해제 시 기존 해제 토큰을 모두 폐기
                    auth.revoke_all()
                    if after_hash and isinstance(data.get("edit_password"), str) and data.get("edit_password") != "":
                        # 잠금을 켜거나 비밀번호를 바꾼 요청자에게는 새 토큰을 바로 발급
                        resp["token"] = auth.issue_token()
                        resp["expires_in"] = EDIT_TOKEN_TTL_SECONDS
                return self._send_json(200, resp)

        # ---------- DELETE ----------
        if method == "DELETE":
            if res == "equipment" and len(rest) == 1 and rest[0].isdigit():
                return self._send_json(200, store.delete_equipment(int(rest[0])))
            if res == "parts" and len(rest) == 1 and rest[0].isdigit():
                return self._send_json(200, store.delete_part(int(rest[0])))
            if res == "logs" and len(rest) == 1 and rest[0].isdigit():
                return self._send_json(200, store.delete_log(int(rest[0])))

        raise ApiError(404, "찾을 수 없는 주소입니다. (%s %s)" % (method, path))

    # ---- 개별 처리 ----
    def _handle_auth_status(self):
        auth = self.server.auth
        enabled = bool(auth.enabled()) if auth is not None else False
        token = (self.headers.get("X-Edit-Token") or "").strip()
        unlocked = True if not enabled else bool(auth.verify_token(token))
        return self._send_json(200, {
            "ok": True,
            "edit_lock_enabled": enabled,
            "unlocked": unlocked,
            "token_ttl_seconds": EDIT_TOKEN_TTL_SECONDS,
        })

    def _handle_auth_unlock(self):
        data = self._read_json(required=False)
        auth = self.server.auth
        if auth is None or not auth.enabled():
            return self._send_json(200, {"ok": True, "edit_lock_enabled": False, "unlocked": True, "token": "",
                                         "message": "편집 잠금이 꺼져 있습니다."})
        pw = data.get("password")
        if not auth.verify_password(pw if isinstance(pw, str) else ""):
            raise ApiError(403, "비밀번호가 올바르지 않습니다.", {"edit_lock_enabled": True})
        token = auth.issue_token()
        return self._send_json(200, {"ok": True, "edit_lock_enabled": True, "unlocked": True, "token": token,
                                     "expires_in": EDIT_TOKEN_TTL_SECONDS})

    def _handle_auth_lock(self):
        data = self._read_json(required=False)
        auth = self.server.auth
        if auth is not None:
            if parse_bool(data.get("all"), default=False):
                auth.revoke_all()
            else:
                auth.revoke((self.headers.get("X-Edit-Token") or "").strip())
        return self._send_json(200, {"ok": True, "locked": True,
                                     "edit_lock_enabled": bool(auth.enabled()) if auth is not None else False})

    def _server_info(self):
        port = self.server.server_address[1]
        ips = get_lan_ips()
        urls = ["http://%s:%d" % (ip, port) for ip in ips]
        auth = getattr(self.server, "auth", None)
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "hostname": socket.gethostname(),
            "port": port,
            "urls": urls,
            "primary_url": urls[0] if urls else "http://localhost:%d" % port,
            "local_url": "http://localhost:%d" % port,
            "lan_available": bool(urls),
            "platform": platform.system(),
            "db_path": self.server.db.path,
            "today": today_str(),
            "server_time": now_str(),
            "edit_lock_enabled": bool(auth.enabled()) if auth is not None else False,
        }

    def _handle_backup_download(self, query):
        fmt = (query.get("format") or "db").strip().lower()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if fmt in ("db", "sqlite", "database"):
            data = self.server.db.backup_bytes()
            return self._send_download(data, "application/octet-stream", "전기설비_DB백업_%s.db" % stamp)
        if fmt == "json":
            obj = self.server.store.export_backup_json()
            data = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
            return self._send_download(data, "application/json; charset=utf-8", "전기설비_JSON백업_%s.json" % stamp)
        raise ApiError(400, "format 값은 db 또는 json 이어야 합니다.")

    def _serve_index(self):
        fpath = os.path.join(STATIC_DIR, "index.html")
        if not os.path.isfile(fpath):
            raise ApiError(500, "static/index.html 파일을 찾을 수 없습니다. 압축을 올바르게 풀었는지 확인하세요.")
        with open(fpath, "rb") as f:
            body = f.read()
        self._send_bytes(200, body, "text/html; charset=utf-8", {"Cache-Control": "no-store, max-age=0"})

    def _serve_static(self, rel):
        rel = rel.lstrip("/").replace("\\", "/")
        if "\x00" in rel:
            raise ApiError(400, "잘못된 경로입니다.")
        root = os.path.realpath(STATIC_DIR)
        target = os.path.realpath(os.path.join(STATIC_DIR, rel))
        if not (target == root or target.startswith(root + os.sep)):
            raise ApiError(403, "접근할 수 없는 경로입니다.")
        if not os.path.isfile(target):
            raise ApiError(404, "파일을 찾을 수 없습니다.")
        ext = os.path.splitext(target)[1].lower()
        ctype = STATIC_MIME_TYPES.get(ext)
        if not ctype:
            ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
        with open(target, "rb") as f:
            body = f.read()
        self._send_bytes(200, body, ctype, {"Cache-Control": "no-store"})


# ======================================================================
#  시작 / 종료
# ======================================================================

def safe_console():
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


# ----------------------------------------------------------------------
#  실행 중인 서버 PID 파일 (v1.3 — 배경 실행·서버종료.bat 용)
# ----------------------------------------------------------------------
def write_pid_file(pid_path):
    try:
        parent = os.path.dirname(pid_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = pid_path + ".tmp"
        with open(tmp, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
        os.replace(tmp, pid_path)
        return True
    except OSError as e:
        sys.stdout.write("[경고] PID 파일을 저장하지 못했습니다: %s (%s)\n" % (pid_path, e))
        return False


def remove_pid_file(pid_path):
    try:
        with open(pid_path, "r", encoding="ascii") as f:
            content = f.read().strip()
        if content == str(os.getpid()):
            os.remove(pid_path)
    except OSError:
        pass


def print_banner(host, port, db_path, settings):
    ips = get_lan_ips()
    lines = []
    lines.append("=" * 64)
    lines.append("  [전기] %s v%s 이(가) 시작되었습니다." % (APP_NAME, APP_VERSION))
    lines.append("-" * 64)
    lines.append("  이 PC에서 접속        : http://localhost:%d" % port)
    if ips:
        lines.append("  같은 사내망 동료 접속 : http://%s:%d" % (ips[0], port))
        for ip in ips[1:]:
            lines.append("                          http://%s:%d  (다른 네트워크)" % (ip, port))
    else:
        lines.append("  같은 사내망 동료 접속 : (네트워크 주소를 찾지 못했습니다. 랜/Wi-Fi 연결 확인)")
    lines.append("  데이터베이스          : %s" % db_path)
    if settings.get("auto_backup_enabled"):
        lines.append("  자동 보조 백업 폴더   : %s (최근 %d개 보관, %.0f분 간격)" % (
            settings.get("backup_dir"), settings.get("backup_keep", DEFAULT_BACKUP_KEEP),
            settings.get("backup_interval_minutes", DEFAULT_BACKUP_INTERVAL_MIN)))
    else:
        lines.append("  자동 보조 백업        : 꺼짐 (웹 화면 상단 [백업 설정]에서 폴더 지정)")
    lines.append("  설비 분류             : %s" % " / ".join(settings.get("categories") or []))
    lines.append("-" * 64)
    lines.append("  * 끄려면 Ctrl+C 를 누르거나 [서버종료.bat] 을 실행하세요.")
    lines.append("  * 백그라운드(검은 창 없이) 실행: [배경실행.vbs] 더블클릭")
    lines.append("  * 동료 PC에서 접속이 안 되면 Windows 방화벽 알림에서 '허용'을 눌러 주세요.")
    lines.append("=" * 64)
    print("\n".join(lines), flush=True)


def build_arg_parser():
    parser = argparse.ArgumentParser(description="%s v%s 사내 서버" % (APP_NAME, APP_VERSION))
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"), help="바인딩 주소 (기본 0.0.0.0)")
    parser.add_argument("--port", type=int, default=None, help="포트 (기본 8080 또는 PORT 환경변수)")
    parser.add_argument("--db", default=os.environ.get("EFM_DB", DEFAULT_DB_PATH), help="SQLite DB 파일 경로")
    parser.add_argument("--settings", default=os.environ.get("EFM_SETTINGS", ""), help="백업 설정 JSON 경로 (기본: DB 옆 settings.json)")
    parser.add_argument("--open", action="store_true", help="시작 후 기본 브라우저로 접속 화면 열기")
    parser.add_argument("--no-seed", action="store_true", help="최초 실행 시 샘플 데이터를 자동 입력하지 않음")
    parser.add_argument("--version", action="version", version="%s %s" % (APP_NAME, APP_VERSION))
    return parser


def main(argv=None):
    safe_console()
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    port = args.port
    if port is None:
        try:
            port = int(os.environ.get("PORT", "8080"))
        except ValueError:
            port = 8080

    db_path = os.path.abspath(args.db)
    settings_path = args.settings or os.path.join(os.path.dirname(db_path), "settings.json")

    db = Database(db_path, seed=not args.no_seed)
    store = FacilityStore(db)
    backup_manager = BackupManager(db, settings_path)
    store.backup_manager = backup_manager
    auth = EditAuth(backup_manager)

    try:
        httpd = FacilityHTTPServer((args.host, port), Handler, store, auth)
    except OSError as e:
        winerr = getattr(e, "winerror", None)
        if e.errno in (errno.EADDRINUSE, 98, 48) or winerr in (10048, 10013):
            print("\n[오류] %d번 포트를 이미 다른 프로그램이 사용하고 있거나 사용할 수 없습니다." % port)
            print("       이미 실행 중인 '전기 설비 관리 시스템' 창이 있지 않은지 확인하세요.")
            print("       다른 포트로 시작하려면:  python server.py --port 8081")
        else:
            print("\n[오류] 서버를 시작하지 못했습니다: %s" % e)
        backup_manager.stop()
        db.close()
        return 1

    print_banner(args.host, port, db_path, backup_manager.public_settings())

    # v1.3 — 실행 중인 서버 PID 를 data 폴더에 기록 (배경 실행 후 [서버종료.bat] 으로 종료)
    pid_path = os.path.join(os.path.dirname(db_path), "server.pid")
    write_pid_file(pid_path)

    if args.open:
        url = "http://localhost:%d" % port
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\n서버를 종료합니다...")
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
        remove_pid_file(pid_path)
        backup_manager.stop()
        db.close()
    return 0
