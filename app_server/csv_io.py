# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — CSV 입출력 모듈 (v1.1 일괄 가져오기 계승 + v1.2 분류 확장)
--------------------------------------------------------------------
- 표준 CSV 양식(UTF-8 BOM) 생성: /api/import/template
- 도메인 CSV 내보내기(설비/부품/이력): /api/export/csv
- 2-pass CSV 일괄 가져오기: 미리보기 검사(dry_run) → 원자적 등록
  * v1.2: 설비 구분(분류)은 현재 설정된 분류 목록을 기준으로 검사하고,
    목록에 없는 새 구분은 주의(warning)로 알린 뒤 커밋 시 새 분류로 자동 등록한다.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date

from .common import (
    ApiError,
    clean_str,
    csv_bytes,
    default_equipment_fields,
    now_str,
    part_is_low,
    parse_bool,
    sanitize_equipment_fields,
    today_str,
)
from .config import (
    EQUIPMENT_BUILTIN_FIELDS,
    IMPORT_HEADERS,
    IMPORT_PREVIEW_LIMIT,
    IMPORT_TEMPLATE_FILES,
    IMPORT_TEMPLATE_ROWS,
    IMPORT_TYPES,
    REQUIRED_IMPORT_HEADERS,
    STATUS_ALIASES,
    WORK_TYPES,
    WORK_TYPE_ALIASES,
)


# ======================================================================
#  v1.3 — 설비 항목(필드) 설정 기반 동적 컬럼
# ======================================================================

EQUIPMENT_PRE_STATUS_BUILTINS = ["location", "voltage", "capacity", "current_rating"]
EQUIPMENT_POST_STATUS_BUILTINS = ["last_inspected", "next_inspection"]
BUILTIN_DEFS_BY_KEY = {d["key"]: d for d in EQUIPMENT_BUILTIN_FIELDS}


def _fields_cfg(field_config):
    if field_config is None:
        return default_equipment_fields()
    return sanitize_equipment_fields(field_config)


def _builtin_state(cfg, key):
    return (cfg.get("builtin") or {}).get(key) or {}


def _builtin_visible(cfg, key):
    return bool(_builtin_state(cfg, key).get("visible", True))


def _builtin_label(cfg, key):
    d = BUILTIN_DEFS_BY_KEY[key]
    return _builtin_state(cfg, key).get("label") or d["label"]


def _builtin_import_header(cfg, key):
    d = BUILTIN_DEFS_BY_KEY[key]
    label = _builtin_label(cfg, key)
    return label if label != d["label"] else d["import_header"]


def _builtin_export_header(cfg, key):
    d = BUILTIN_DEFS_BY_KEY[key]
    label = _builtin_label(cfg, key)
    return label if label != d["label"] else d["export_header"]


def _norm_hdr(value):
    return re.sub(r"\s+", "", str(value if value is not None else "").replace("\ufeff", "")).strip("*")


def equipment_import_columns(cfg, include_hidden_custom=False):
    """설비 CSV 가져오기/양식 내부 컬럼 목록 (표시 중인 기본 항목 + 사용자 항목).

    internal: 요청 안에서 값을 찾을 때 쓰는 키 (기본 항목은 원래 머리글, 사용자 항목은 cf::키)
    header  : 실제 CSV 머리글 (이름을 바꿨으면 바뀐 이름)
    """
    cfg = _fields_cfg(cfg)
    cols = [
        {"internal": "설비코드", "header": "설비코드", "kind": "core"},
        {"internal": "설비명", "header": "설비명", "kind": "core"},
        {"internal": "구분", "header": "구분", "kind": "core"},
        {"internal": "상위설비코드", "header": "상위설비코드", "kind": "core"},
    ]

    def add_builtin(key):
        if not _builtin_visible(cfg, key):
            return
        d = BUILTIN_DEFS_BY_KEY[key]
        cols.append({"internal": d["import_header"], "header": _builtin_import_header(cfg, key),
                     "kind": "builtin", "key": key})

    for key in EQUIPMENT_PRE_STATUS_BUILTINS:
        add_builtin(key)
    cols.append({"internal": "상태", "header": "상태", "kind": "core"})
    for key in EQUIPMENT_POST_STATUS_BUILTINS:
        add_builtin(key)
    for c in cfg["custom"]:
        if not include_hidden_custom and not c.get("visible", True):
            continue
        cols.append({"internal": "cf::" + c["key"], "header": c["label"], "kind": "custom",
                     "key": c["key"], "custom": c})
    add_builtin("notes")
    return cols


def equipment_export_columns(cfg):
    """설비 CSV 내보내기 컬럼 목록 (고정 열 + 표시 중인 기본·사용자 항목)."""
    cfg = _fields_cfg(cfg)
    cols = [
        {"key": "id", "header": "번호"},
        {"key": "name", "header": "설비명"},
        {"key": "code", "header": "코드"},
        {"key": "category", "header": "구분"},
        {"key": "parent_name", "header": "상위 설비"},
    ]
    for key in EQUIPMENT_PRE_STATUS_BUILTINS:
        if _builtin_visible(cfg, key):
            cols.append({"key": key, "header": _builtin_export_header(cfg, key)})
    cols.append({"key": "status", "header": "상태"})
    for key in EQUIPMENT_POST_STATUS_BUILTINS:
        if _builtin_visible(cfg, key):
            cols.append({"key": key, "header": _builtin_export_header(cfg, key)})
    for c in cfg["custom"]:
        if c.get("visible", True):
            cols.append({"key": "cf::" + c["key"], "header": c["label"], "custom": c})
    if _builtin_visible(cfg, "notes"):
        cols.append({"key": "notes", "header": _builtin_export_header(cfg, "notes")})
    return cols


def _custom_sample_value(field):
    ftype = field.get("type") or "text"
    if ftype == "number":
        return "0"
    if ftype == "date":
        return "2026-01-01"
    if ftype == "select":
        opts = field.get("options") or []
        return str(opts[0]) if opts else ""
    return "예시값"


# ======================================================================
#  CSV 일괄 가져오기 도우미
# ======================================================================

def strip_code_fences(text):
    """Gemini/Claude 가 그대로 붙여넣은 ```csv ... ``` 코드블록에서 CSV 본문만 꺼낸다.

    - 앞뒤 설명 문장이 있어도 코드블록 안의 내용만 사용
    - 닫는 ``` 가 잘려 나간 붙여넣기도 허용
    - 마크다운 펜스가 없으면 입력 전체를 CSV 로 간주
    """
    if text is None:
        return ""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8-sig", errors="replace")
    s = str(text).replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.findall(r"```[^\n`]*\n(.*?)```", s, flags=re.S)
    if not blocks:
        m = re.search(r"```[^\n`]*\n(.*)$", s, flags=re.S)
        if m:
            blocks = [m.group(1)]
    if blocks:
        for b in blocks:
            if "," in b or "\t" in b:
                if b.strip():
                    return b.strip("\n")
        return blocks[0].strip("\n")
    return s.strip("\n")


def normalize_import_date(value):
    """'2026-12-15', '2026.12.15', '2026/12/15', '2026년 12월 15일', '20261215' → 'YYYY-MM-DD'.

    빈 값은 '' 을 돌려주고, 해석할 수 없으면 ValueError.
    """
    s = str(value if value is not None else "").strip()
    if not s:
        return ""
    core = s[:10] if re.match(r"^\d{4}-\d{2}-\d{2}[ T]", s) else s
    m = re.match(r"^(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})\s*\.?$", core)
    if not m:
        m = re.match(r"^(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일$", s)
    if not m:
        m = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if not m:
        raise ValueError("bad date")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        raise ValueError("bad date")


def parse_import_int(value, label):
    """빈칸 → None. '3', '3개', '1,200', '3.0' 허용. 음수/소수/문자는 ValueError."""
    s = str(value if value is not None else "").strip()
    if s == "":
        return None
    s = s.replace(",", "")
    s = re.sub(r"\s*(개|EA|ea|매|롤)\s*$", "", s).strip()
    s = s.replace(" ", "")
    m = re.match(r"^(\d+)(?:\.0+)?$", s)
    if not m:
        if re.match(r"^-\d+(?:\.0+)?$", s):
            raise ValueError("%s '%s'은(는) 0 이상의 숫자여야 합니다." % (label, value))
        raise ValueError("%s '%s'이(가) 올바른 숫자가 아닙니다." % (label, value))
    n = int(m.group(1))
    if n > 1_000_000:
        raise ValueError("%s '%s'이(가) 너무 큽니다." % (label, value))
    return n


def parse_import_rows(csv_text, typ, field_config=None):
    """CSV 텍스트 → [(행번호, {표준열이름: 값}), ...].

    - UTF-8 BOM, \r\n, 따옴표로 감싼 쉼표·줄바꿈, ```csv 코드블록 처리
    - 엑셀에서 복사한 탭 구분 텍스트도 허용
    - 머리글 열 순서가 달라도 열 이름으로 찾고, 모르는 열은 무시
    - v1.3: 설비(type=equipment)는 field_config 에 따라 표시 중인 기본 항목 + 사용자 항목 머리글을 인식
    """
    if typ not in IMPORT_HEADERS:
        raise ApiError(400, "type 값은 equipment, parts, logs 중 하나여야 합니다.")
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ApiError(400, "CSV 내용이 비어 있습니다. 파일을 선택하거나 텍스트를 붙여넣어 주세요.")
    body = strip_code_fences(csv_text)
    first_line = ""
    for ln in body.split("\n"):
        if ln.strip():
            first_line = ln
            break
    if not first_line.strip():
        raise ApiError(400, "CSV 내용이 비어 있습니다.")
    delimiter = "\t" if ("\t" in first_line and "," not in first_line) else ","
    try:
        raw_rows = list(csv.reader(io.StringIO(body, newline=""), delimiter=delimiter))
    except csv.Error as e:
        raise ApiError(400, "CSV 형식을 해석할 수 없습니다: %s" % e)

    if typ == "equipment" and field_config is not None:
        cfg = _fields_cfg(field_config)
        cols = equipment_import_columns(cfg, include_hidden_custom=True)
        canonical = [c["internal"] for c in cols]
        display_headers = [c["header"] for c in cols]
        alias = {}
        for c in cols:
            alias[_norm_hdr(c["header"])] = c["internal"]
            if c["kind"] == "builtin":
                d = BUILTIN_DEFS_BY_KEY[c["key"]]
                alias.setdefault(_norm_hdr(d["import_header"]), c["internal"])
                alias.setdefault(_norm_hdr(d["label"]), c["internal"])
    else:
        canonical = list(IMPORT_HEADERS[typ])
        display_headers = list(canonical)
        alias = {_norm_hdr(h): h for h in canonical}
    canon_norm = alias
    header_idx = None
    col_map = None
    for i, row in enumerate(raw_rows):
        cells = [str(c or "").strip() for c in row]
        if not any(cells):
            continue
        mapped = {}
        for j, cell in enumerate(cells):
            key = _norm_hdr(cell)
            if key in canon_norm and canon_norm[key] not in mapped:
                mapped[canon_norm[key]] = j
        missing = [h for h in REQUIRED_IMPORT_HEADERS[typ] if h not in mapped]
        if missing:
            raise ApiError(
                400,
                "CSV 머리글을 인식할 수 없습니다. %s 열이 필요합니다.\n표준 양식 머리글: %s\n받은 머리글: %s" % (
                    ", ".join("'%s'" % m for m in missing), ",".join(display_headers), " | ".join(cells[:10]) or "(빈 줄)"),
            )
        header_idx, col_map = i, mapped
        break
    if col_map is None:
        raise ApiError(400, "CSV에 머리글 줄이 없습니다. 표준 양식을 받아 사용해 주세요.")

    out = []
    for i in range(header_idx + 1, len(raw_rows)):
        row = raw_rows[i]
        if not any(str(c or "").strip() for c in row):
            continue
        rec = {}
        for h in canonical:
            j = col_map.get(h)
            rec[h] = str(row[j]).strip() if (j is not None and j < len(row) and row[j] is not None) else ""
        out.append((i + 1, rec))
    return out


def import_template(typ, field_config=None):
    """표준 CSV 양식 (UTF-8 BOM) 바이트와 파일 이름."""
    if typ not in IMPORT_TYPES:
        raise ApiError(400, "type 값은 equipment, parts, logs 중 하나여야 합니다.")
    if typ == "equipment":
        cfg = _fields_cfg(field_config)
        cols = equipment_import_columns(cfg)
        header = [c["header"] for c in cols]
        base_rows = IMPORT_TEMPLATE_ROWS["equipment"]
        # 기본 예시 행을 내부 키 → 값 매핑으로 바꾼다
        sample_maps = []
        for r_idx in range(2):
            old = base_rows[r_idx]
            m = {
                "설비코드": old[0], "설비명": old[1], "구분": old[2], "상위설비코드": old[3],
                "설치위치": old[4], "전압": old[5], "용량": old[6], "정격전류": old[7],
                "상태": old[8], "최근점검일": old[9], "차기점검일": old[10], "비고": old[11],
            }
            sample_maps.append(m)
        rows_out = []
        for r_idx in range(2):
            row = []
            for c in cols:
                if c["kind"] == "core":
                    row.append(sample_maps[r_idx].get(c["internal"], ""))
                elif c["kind"] == "builtin":
                    row.append(sample_maps[r_idx].get(c["internal"], ""))
                else:
                    row.append(_custom_sample_value(c["custom"]))
            rows_out.append(row)
        return csv_bytes(header, rows_out), IMPORT_TEMPLATE_FILES[typ]
    data = csv_bytes(IMPORT_HEADERS[typ], IMPORT_TEMPLATE_ROWS[typ])
    return data, IMPORT_TEMPLATE_FILES[typ]


# ======================================================================
#  설비 일괄 가져오기 계획 / 적용
# ======================================================================

def plan_equipment_import(db, rows, mode, categories, field_config=None):
    errors, warnings, ops = [], [], []
    categories = list(categories or [])
    field_cfg = _fields_cfg(field_config)
    custom_defs = list(field_cfg.get("custom") or [])
    db_rows = db.query_all("SELECT * FROM equipment ORDER BY id")
    existing_by_code = {}
    id_to_code = {}
    for r in db_rows:
        code = (r["code"] or "").strip()
        if code:
            id_to_code[r["id"]] = code
            existing_by_code.setdefault(code, r)
    existing_parent_code = {}
    for r in db_rows:
        code = (r["code"] or "").strip()
        if code:
            existing_parent_code[code] = id_to_code.get(r["parent_id"], "") or ""
    # 기존 설비 트리 (자기 하위를 상위로 지정하는 순환 방지용)
    children_map = {}
    for r in db_rows:
        if r["parent_id"] is not None:
            children_map.setdefault(r["parent_id"], []).append(r["id"])

    def existing_descendants(eid):
        out, stack = set(), list(children_map.get(eid, []))
        while stack:
            x = stack.pop()
            if x in out:
                continue
            out.add(x)
            stack.extend(children_map.get(x, []))
        return out

    batch_codes = {}
    for row_no, rec in rows:
        row_errs = []
        name = clean_str(rec.get("설비명"), 120)
        if not name:
            row_errs.append("설비명이 비어 있습니다.")
        code = clean_str(rec.get("설비코드"), 60)
        cat_raw = clean_str(rec.get("구분"), 40)
        if cat_raw and cat_raw not in categories:
            warnings.append({"row": row_no, "message": "구분 '%s'은(는) 현재 설비 분류 목록(%s)에 없습니다. 입력한 구분 그대로 등록하며, 새 분류로 자동 추가됩니다." % (
                cat_raw, " / ".join(categories))})
        status_raw = clean_str(rec.get("상태"), 20)
        status_norm = ""
        if status_raw:
            if status_raw in ("정상", "점검필요", "고장", "대기"):
                status_norm = status_raw
            else:
                alias = STATUS_ALIASES.get(status_raw) or STATUS_ALIASES.get(status_raw.lower())
                if alias:
                    status_norm = alias
                    warnings.append({"row": row_no, "message": "상태 '%s'을(를) '%s'(으)로 바꿔 처리했습니다." % (status_raw, alias)})
                else:
                    status_norm = "정상"
                    warnings.append({"row": row_no, "message": "상태 '%s'을(를) 알 수 없어 '정상'으로 처리했습니다. (가능: %s)" % (
                        status_raw, " / ".join(("정상", "점검필요", "고장", "대기")))})
        last_raw = clean_str(rec.get("최근점검일"), 40)
        next_raw = clean_str(rec.get("차기점검일"), 40)
        last_date = next_date = ""
        if last_raw:
            try:
                last_date = normalize_import_date(last_raw)
            except ValueError:
                row_errs.append("최근점검일 '%s'이(가) 올바른 날짜(YYYY-MM-DD)가 아닙니다." % last_raw)
        if next_raw:
            try:
                next_date = normalize_import_date(next_raw)
            except ValueError:
                row_errs.append("차기점검일 '%s'이(가) 올바른 날짜(YYYY-MM-DD)가 아닙니다." % next_raw)
        parent_code = clean_str(rec.get("상위설비코드"), 60)
        location = clean_str(rec.get("설치위치"), 200)
        voltage = clean_str(rec.get("전압"), 60)
        capacity = clean_str(rec.get("용량"), 60)
        current_rating = clean_str(rec.get("정격전류"), 60)
        notes = clean_str(rec.get("비고"), 2000)
        # v1.3 — 사용자 항목(custom_fields): 형식별 기본 검사
        custom_vals = {}
        for cd in custom_defs:
            ckey = cd["key"]
            clabel = cd["label"]
            craw = clean_str(rec.get("cf::" + ckey), 500)
            ctype = cd.get("type") or "text"
            if craw:
                if ctype == "number":
                    compact = craw.replace(",", "").strip()
                    if not re.match(r"^-?\d+(?:\.\d+)?$", compact):
                        row_errs.append("%s '%s'은(는) 숫자여야 합니다." % (clabel, craw))
                elif ctype == "date":
                    try:
                        craw = normalize_import_date(craw)
                    except ValueError:
                        row_errs.append("%s '%s'은(는) 올바른 날짜(YYYY-MM-DD)가 아닙니다." % (clabel, craw))
                elif ctype == "select":
                    opts = cd.get("options") or []
                    if opts and craw not in opts:
                        warnings.append({"row": row_no, "message": "%s '%s'을(를) 선택목록(%s)에 없는 값이라 입력한 그대로 저장합니다." % (
                            clabel, craw, " / ".join(opts))})
            custom_vals[ckey] = craw
        if row_errs:
            errors.append({"row": row_no, "message": " / ".join(row_errs)})
            continue

        in_db = bool(code) and code in existing_by_code
        in_batch = bool(code) and code in batch_codes
        if in_db or in_batch:
            action = "skip" if mode == "skip" else "update"
        else:
            action = "insert"
        if in_batch and action != "skip":
            warnings.append({"row": row_no, "message": "같은 설비코드 '%s'가 이 파일의 앞 행에도 있습니다. 이 행의 값으로 덮어씁니다." % code})
        if code:
            batch_codes.setdefault(code, row_no)
        cat_display = cat_raw or ("기타" if action == "insert" else "기존 유지")
        if status_raw:
            stat_display = status_norm
        else:
            stat_display = "정상" if action == "insert" else "기존 유지"
        preview = {
                "code": code, "name": name, "category": cat_display, "parent_code": parent_code,
                "status": stat_display, "location": location, "voltage": voltage, "capacity": capacity,
                "current_rating": current_rating, "last_inspected": last_date or last_raw,
                "next_inspection": next_date or next_raw, "notes": notes,
            }
        for cd in custom_defs:
            preview["cf::" + cd["key"]] = custom_vals.get(cd["key"], "")
        ops.append({
            "row": row_no, "action": action, "code": code,
            "data": {
                "name": name, "category_raw": cat_raw, "status_raw": status_raw, "status_norm": status_norm,
                "location": location, "voltage": voltage, "capacity": capacity, "current_rating": current_rating,
                "last_date_raw": last_raw, "last_inspected": last_date,
                "next_date_raw": next_raw, "next_inspection": next_date,
                "notes": notes, "parent_code": parent_code,
                "custom": {k: v for k, v in custom_vals.items() if v != ""},
            },
            "preview": preview,
        })

    # 2-pass 상위설비코드 해석:
    #  - 기존 DB 의 설비코드 + 이 파일 안의 설비코드(행 순서 무관) 모두에서 찾는다.
    #  - 한 행에 오류가 있으면 그 행을 제외하고, 그 행을 상위로 삼는 행도 다시 검사한다.
    while True:
        changed = False
        valid_codes = set(existing_by_code.keys()) | {op["code"] for op in ops if op["code"]}
        eff = dict(existing_parent_code)
        for op in ops:
            if op["action"] == "skip" or not op["code"]:
                continue
            if op["data"]["parent_code"]:
                eff[op["code"]] = op["data"]["parent_code"]
            elif op["code"] not in eff:
                eff[op["code"]] = ""
        surviving = []
        for op in ops:
            pc = op["data"]["parent_code"]
            if op["action"] == "skip" or not pc:
                surviving.append(op)
                continue
            code0 = op["code"]
            if code0 and pc == code0:
                errors.append({"row": op["row"], "message": "상위설비코드 '%s'이(가) 자기 자신의 설비코드입니다. 최상위로 두려면 상위설비코드를 비워 주세요." % pc})
                changed = True
                continue
            if pc not in valid_codes:
                errors.append({"row": op["row"], "message": "상위설비코드 '%s'을(를) 찾을 수 없습니다. 기존 설비코드이거나 이 파일에 포함된 설비코드여야 합니다." % pc})
                changed = True
                continue
            cyclic = False
            cur = pc
            seen = set([code0]) if code0 else set()
            while cur:
                if cur in seen:
                    cyclic = True
                    break
                seen.add(cur)
                cur = eff.get(cur, "")
            if not cyclic and op["action"] == "update" and code0 in existing_by_code:
                target = existing_by_code.get(pc)
                if target is not None and target["id"] in existing_descendants(existing_by_code[code0]["id"]):
                    cyclic = True
            if cyclic:
                errors.append({"row": op["row"], "message": "상위설비코드 '%s' 연결이 순환 참조(자기 자신을 상위로 가지는 구조)를 만듭니다." % pc})
                changed = True
                continue
            surviving.append(op)
        ops = surviving
        if not changed:
            break
    return errors, warnings, ops


def apply_equipment_import(c, ops):
    ts = now_str()
    code_to_id = {}
    for r in c.execute("SELECT id, code FROM equipment ORDER BY id").fetchall():
        code = (r["code"] or "").strip()
        if code:
            code_to_id.setdefault(code, r["id"])
    inserted = updated = skipped = 0
    pending_parents = []
    for op in ops:
        action = op["action"]
        d = op["data"]
        code = op["code"]
        if action == "skip":
            skipped += 1
            continue
        if action == "insert":
            cf_json = json.dumps(d.get("custom") or {}, ensure_ascii=False)
            cur = c.execute(
                """INSERT INTO equipment (name, code, category, parent_id, location, voltage, capacity,
                       current_rating, status, last_inspected, next_inspection, notes, custom_fields,
                       is_sample, created_at, updated_at)
                   VALUES (?,?,?,NULL,?,?,?,?,?,?,?,?,?,0,?,?)""",
                (d["name"], code, d["category_raw"] or "기타", d["location"], d["voltage"], d["capacity"],
                 d["current_rating"], d["status_norm"] or "정상", d["last_inspected"], d["next_inspection"],
                 d["notes"], cf_json, ts, ts),
            )
            new_id = cur.lastrowid
            if code:
                code_to_id[code] = new_id
            if d["parent_code"]:
                pending_parents.append((new_id, d["parent_code"]))
            inserted += 1
        else:  # update (빈 칸은 기존 값 유지)
            eid = code_to_id.get(code)
            if eid is None:
                raise ApiError(409, "%d행의 설비코드 '%s'을(를) 찾을 수 없습니다. 다시 시도해 주세요." % (op["row"], code))
            existing = c.execute("SELECT * FROM equipment WHERE id=?", (eid,)).fetchone()
            if existing is None:
                raise ApiError(409, "%d행의 설비코드 '%s'을(를) 찾을 수 없습니다. 다시 시도해 주세요." % (op["row"], code))
            new_cat = d["category_raw"] or existing["category"]
            new_status = d["status_norm"] if d["status_raw"] else existing["status"]
            new_loc = d["location"] if d["location"] != "" else existing["location"]
            new_volt = d["voltage"] if d["voltage"] != "" else existing["voltage"]
            new_cap = d["capacity"] if d["capacity"] != "" else existing["capacity"]
            new_cur = d["current_rating"] if d["current_rating"] != "" else existing["current_rating"]
            new_last = d["last_inspected"] if d["last_date_raw"] != "" else existing["last_inspected"]
            new_next = d["next_inspection"] if d["next_date_raw"] != "" else existing["next_inspection"]
            new_notes = d["notes"] if d["notes"] != "" else existing["notes"]
            # v1.3 — 사용자 항목: 빈 칸은 기존 값 유지, 값이 있으면 덮어쓰기
            try:
                old_cf = json.loads(existing["custom_fields"]) if existing["custom_fields"] else {}
            except (ValueError, TypeError, KeyError, IndexError):
                old_cf = {}
            if not isinstance(old_cf, dict):
                old_cf = {}
            new_cf = dict(old_cf)
            for ck, cv in (d.get("custom") or {}).items():
                if cv != "":
                    new_cf[ck] = cv
            c.execute(
                """UPDATE equipment SET name=?, category=?, location=?, voltage=?, capacity=?, current_rating=?,
                       status=?, last_inspected=?, next_inspection=?, notes=?, custom_fields=?, is_sample=0, updated_at=? WHERE id=?""",
                (d["name"], new_cat, new_loc, new_volt, new_cap, new_cur, new_status, new_last, new_next,
                 new_notes, json.dumps(new_cf, ensure_ascii=False), ts, eid),
            )
            if d["parent_code"]:
                pending_parents.append((eid, d["parent_code"]))
            updated += 1
    # 2차: 새로 등록한 행까지 포함해 상위설비코드 → parent_id 확정
    for eid, pcode in pending_parents:
        pid = code_to_id.get(pcode)
        if pid is not None and pid != eid:
            c.execute("UPDATE equipment SET parent_id=?, updated_at=? WHERE id=?", (pid, ts, eid))
    return inserted, updated, skipped


# ======================================================================
#  부품 일괄 가져오기 계획 / 적용
# ======================================================================

def plan_parts_import(db, rows, mode):
    errors, warnings, ops = [], [], []
    code_to_eqid = {}
    for r in db.query_all("SELECT id, code FROM equipment ORDER BY id"):
        code = (r["code"] or "").strip()
        if code:
            code_to_eqid.setdefault(code, r["id"])
    existing_by_key = {}
    for r in db.query_all("SELECT * FROM parts ORDER BY id"):
        key = ((r["name"] or "").strip(), (r["spec"] or "").strip())
        existing_by_key.setdefault(key, r)
    batch_keys = {}
    for row_no, rec in rows:
        row_errs = []
        name = clean_str(rec.get("부품명"), 120)
        if not name:
            row_errs.append("부품명이 비어 있습니다.")
        category = clean_str(rec.get("품목"), 40)
        spec = clean_str(rec.get("규격"), 200)
        eq_code = clean_str(rec.get("연결설비코드"), 60)
        if eq_code and eq_code not in code_to_eqid:
            row_errs.append("연결설비코드 '%s'을(를) 찾을 수 없습니다. 설비를 먼저 등록하거나 코드를 확인하세요." % eq_code)
        nums = {}
        for col, key, label in (("장착수량", "installed_qty", "장착수량"),
                                ("예비재고", "stock_qty", "예비재고"),
                                ("최소재고", "min_stock", "최소재고")):
            try:
                nums[key] = parse_import_int(rec.get(col), label)
            except ValueError as ve:
                row_errs.append(str(ve))
        location = clean_str(rec.get("보관위치"), 120)
        notes = clean_str(rec.get("비고"), 2000)
        if row_errs:
            errors.append({"row": row_no, "message": " / ".join(row_errs)})
            continue
        key = (name, spec)
        in_db = key in existing_by_key
        in_batch = key in batch_keys
        if in_db or in_batch:
            action = "skip" if mode == "skip" else "update"
        else:
            action = "insert"
        batch_keys.setdefault(key, row_no)
        ops.append({
            "row": row_no, "action": action, "key": key,
            "data": {
                "name": name, "category": category, "spec": spec, "equipment_code": eq_code,
                "installed_qty": nums.get("installed_qty"), "stock_qty": nums.get("stock_qty"),
                "min_stock": nums.get("min_stock"), "location": location, "notes": notes,
            },
            "preview": {
                "name": name, "category": category, "spec": spec, "equipment_code": eq_code,
                "stock_qty": "" if nums.get("stock_qty") is None else nums.get("stock_qty"),
                "min_stock": "" if nums.get("min_stock") is None else nums.get("min_stock"),
            },
        })
    return errors, warnings, ops


def apply_parts_import(c, ops):
    ts = now_str()
    code_to_eqid = {}
    for r in c.execute("SELECT id, code FROM equipment ORDER BY id").fetchall():
        code = (r["code"] or "").strip()
        if code:
            code_to_eqid.setdefault(code, r["id"])
    key_to_id = {}
    for r in c.execute("SELECT id, name, spec FROM parts ORDER BY id").fetchall():
        key_to_id.setdefault(((r["name"] or "").strip(), (r["spec"] or "").strip()), r["id"])
    inserted = updated = skipped = 0
    for op in ops:
        action = op["action"]
        d = op["data"]
        if action == "skip":
            skipped += 1
            continue
        eq_id = code_to_eqid.get(d["equipment_code"]) if d["equipment_code"] else None
        if action == "insert":
            cur = c.execute(
                """INSERT INTO parts (name, category, spec, equipment_id, installed_qty, stock_qty, min_stock,
                       location, notes, is_sample, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,0,?,?)""",
                (d["name"], d["category"], d["spec"], eq_id,
                 d["installed_qty"] if d["installed_qty"] is not None else 0,
                 d["stock_qty"] if d["stock_qty"] is not None else 0,
                 d["min_stock"] if d["min_stock"] is not None else 0,
                 d["location"], d["notes"], ts, ts),
            )
            key_to_id[(d["name"], d["spec"])] = cur.lastrowid
            inserted += 1
        else:  # update (빈 칸은 기존 값 유지)
            pid = key_to_id.get((d["name"], d["spec"]))
            existing = c.execute("SELECT * FROM parts WHERE id=?", (pid,)).fetchone() if pid is not None else None
            if existing is None:
                raise ApiError(409, "%d행 부품 '%s'을(를) 찾을 수 없습니다. 다시 시도해 주세요." % (op["row"], d["name"]))
            new_cat = d["category"] if d["category"] != "" else existing["category"]
            new_eq = eq_id if d["equipment_code"] else existing["equipment_id"]
            new_installed = d["installed_qty"] if d["installed_qty"] is not None else existing["installed_qty"]
            new_stock = d["stock_qty"] if d["stock_qty"] is not None else existing["stock_qty"]
            new_min = d["min_stock"] if d["min_stock"] is not None else existing["min_stock"]
            new_loc = d["location"] if d["location"] != "" else existing["location"]
            new_notes = d["notes"] if d["notes"] != "" else existing["notes"]
            c.execute(
                """UPDATE parts SET category=?, equipment_id=?, installed_qty=?, stock_qty=?, min_stock=?,
                       location=?, notes=?, is_sample=0, updated_at=? WHERE id=?""",
                (new_cat, new_eq, new_installed, new_stock, new_min, new_loc, new_notes, ts, pid),
            )
            updated += 1
    return inserted, updated, skipped


# ======================================================================
#  유지보수 이력 일괄 가져오기 계획 / 적용
# ======================================================================

def plan_logs_import(db, rows, mode, deduct_stock):
    errors, warnings, ops = [], [], []
    code_to_eqid = {}
    for r in db.query_all("SELECT id, code FROM equipment ORDER BY id"):
        code = (r["code"] or "").strip()
        if code:
            code_to_eqid.setdefault(code, r["id"])
    db_parts = db.query_all("SELECT id, name, stock_qty FROM parts ORDER BY id")
    parts_by_name = {}
    parts_by_lower = {}
    for r in db_parts:
        parts_by_name.setdefault((r["name"] or "").strip(), r)
        parts_by_lower.setdefault((r["name"] or "").strip().lower(), r)
    stock_sim = {r["id"]: int(r["stock_qty"] or 0) for r in db_parts}
    existing_log_keys = set()
    if mode == "skip":
        for r in db.query_all("SELECT work_date, equipment_id, work_type, worker, description FROM logs"):
            existing_log_keys.add(((r["work_date"] or "").strip(), r["equipment_id"],
                                   (r["work_type"] or "").strip(), (r["worker"] or "").strip(),
                                   (r["description"] or "").strip()))
    batch_log_keys = set()
    today = today_str()
    for row_no, rec in rows:
        row_errs = []
        date_raw = clean_str(rec.get("작업일"), 40)
        if not date_raw:
            work_date = today
            warnings.append({"row": row_no, "message": "작업일이 비어 있어 오늘(%s) 날짜로 처리했습니다." % today})
        else:
            try:
                work_date = normalize_import_date(date_raw)
            except ValueError:
                work_date = ""
                row_errs.append("작업일 '%s'이(가) 올바른 날짜(YYYY-MM-DD)가 아닙니다." % date_raw)
        eq_code = clean_str(rec.get("설비코드"), 60)
        equipment_id = None
        if eq_code:
            equipment_id = code_to_eqid.get(eq_code)
            if equipment_id is None:
                row_errs.append("설비코드 '%s'을(를) 찾을 수 없습니다. 설비를 먼저 등록하거나 코드를 확인하세요." % eq_code)
        wt_raw = clean_str(rec.get("작업구분"), 30)
        work_type = "정기점검"
        if wt_raw:
            if wt_raw in WORK_TYPES:
                work_type = wt_raw
            else:
                alias = WORK_TYPE_ALIASES.get(wt_raw) or WORK_TYPE_ALIASES.get(wt_raw.lower())
                if alias:
                    work_type = alias
                    warnings.append({"row": row_no, "message": "작업구분 '%s'을(를) '%s'(으)로 바꿔 처리했습니다." % (wt_raw, alias)})
                else:
                    work_type = "정기점검"
                    warnings.append({"row": row_no, "message": "작업구분 '%s'을(를) 알 수 없어 '정기점검'으로 처리했습니다. (가능: %s)" % (
                        wt_raw, " / ".join(WORK_TYPES))})
        worker = clean_str(rec.get("작업자"), 60)
        description = clean_str(rec.get("작업내용"), 4000)
        if not description:
            row_errs.append("작업내용이 비어 있습니다.")
        part_name_raw = clean_str(rec.get("사용부품명"), 120)
        part_row = None
        if part_name_raw:
            part_row = parts_by_name.get(part_name_raw) or parts_by_lower.get(part_name_raw.lower())
            if part_row is None:
                row_errs.append("사용부품명 '%s'을(를) 찾을 수 없습니다. 부품을 먼저 등록하거나 부품명을 확인하세요." % part_name_raw)
        try:
            qty = parse_import_int(rec.get("사용수량"), "사용수량")
        except ValueError as ve:
            qty = None
            row_errs.append(str(ve))
        if qty is None:
            qty = 0
        part_id = part_row["id"] if part_row is not None else None
        if qty > 0 and part_id is None and not part_name_raw:
            row_errs.append("사용수량이 %d개인데 사용부품명이 비어 있습니다." % qty)
        part_qty = qty if part_id is not None else 0
        if part_id is not None and part_qty == 0:
            warnings.append({"row": row_no, "message": "사용수량이 0이어서 사용부품 '%s' 연결을 비웁니다." % part_row["name"]})
            part_id = None
        if part_id is not None and part_qty > 0 and deduct_stock:
            avail = stock_sim.get(part_id, 0)
            if avail < part_qty:
                row_errs.append("부품 '%s' 재고가 부족합니다. (남은 재고 %d개, 필요 %d개)" % (part_row["name"], avail, part_qty))
        notes = clean_str(rec.get("비고"), 2000)
        if row_errs:
            errors.append({"row": row_no, "message": " / ".join(row_errs)})
            continue
        if part_id is not None and part_qty > 0 and deduct_stock:
            stock_sim[part_id] = stock_sim.get(part_id, 0) - part_qty
        key = (work_date, equipment_id, work_type, worker, description)
        action = "insert"
        if mode == "skip" and (key in existing_log_keys or key in batch_log_keys):
            action = "skip"
        batch_log_keys.add(key)
        desc_preview = (description[:120] + "…") if len(description) > 120 else description
        ops.append({
            "row": row_no, "action": action,
            "data": {"work_date": work_date, "equipment_id": equipment_id, "equipment_code": eq_code,
                     "work_type": work_type, "worker": worker, "description": description,
                     "part_id": part_id, "part_qty_used": part_qty, "notes": notes},
            "preview": {"work_date": work_date, "equipment_code": eq_code, "work_type": work_type,
                        "worker": worker, "description": desc_preview,
                        "part_name": part_row["name"] if (part_row is not None and part_id is not None) else "",
                        "part_qty_used": part_qty},
        })
    return errors, warnings, ops


def apply_logs_import(c, ops, deduct_stock):
    ts = now_str()
    inserted = skipped = 0
    for op in ops:
        if op["action"] == "skip":
            skipped += 1
            continue
        d = op["data"]
        if deduct_stock and d["part_id"] is not None and d["part_qty_used"] > 0:
            cur = c.execute(
                "UPDATE parts SET stock_qty = stock_qty - ?, updated_at=? WHERE id=? AND stock_qty >= ?",
                (d["part_qty_used"], ts, d["part_id"], d["part_qty_used"]),
            )
            if cur.rowcount != 1:
                raise ApiError(409, "%d행: 부품 재고가 부족해 등록을 취소했습니다. (부품 ID %s)" % (op["row"], d["part_id"]))
        c.execute(
            """INSERT INTO logs (equipment_id, work_date, work_type, worker, description, part_id,
                   part_qty_used, notes, is_sample, created_at)
               VALUES (?,?,?,?,?,?,?,?,0,?)""",
            (d["equipment_id"], d["work_date"], d["work_type"], d["worker"], d["description"],
             d["part_id"], d["part_qty_used"], d["notes"], ts),
        )
        inserted += 1
    return inserted, 0, skipped


def import_result(typ, mode, dry_run, plan, applied=None):
    ops = plan["ops"]
    to_insert = sum(1 for op in ops if op["action"] == "insert")
    to_update = sum(1 for op in ops if op["action"] == "update")
    to_skip = sum(1 for op in ops if op["action"] == "skip")
    errors = plan["errors"]
    warnings = plan["warnings"]
    items = []
    for e in errors:
        items.append({"row": e["row"], "action": "error", "message": e["message"]})
    for op in ops:
        item = {"row": op["row"], "action": op["action"]}
        item.update(op.get("preview") or {})
        items.append(item)
    items.sort(key=lambda x: x["row"])
    result = {
        "ok": True,
        "type": typ,
        "mode": mode,
        "dry_run": bool(dry_run),
        "committed": applied is not None,
        "total_rows": plan["total_rows"],
        "to_insert": to_insert,
        "to_update": to_update,
        "to_skip": to_skip,
        "valid_count": to_insert + to_update,
        "error_count": len(errors),
        "failed": len(errors),
        "errors": errors,
        "warnings": warnings,
        "preview": items[:IMPORT_PREVIEW_LIMIT],
        "preview_total": len(items),
        "preview_truncated": len(items) > IMPORT_PREVIEW_LIMIT,
        "new_categories": list(plan.get("new_categories") or []),
        "inserted": 0,
        "updated": 0,
        "skipped": 0,
    }
    if applied is not None:
        inserted, updated, skipped = applied
        result["inserted"] = inserted
        result["updated"] = updated
        result["skipped"] = skipped
        result["message"] = "신규 %d건 · 수정 %d건 · 건너뜀 %d건 · 오류 %d건" % (inserted, updated, skipped, len(errors))
    return result


def _new_equipment_categories(ops, categories):
    """이번 설비 가져오기에서 처음 등장한(현재 분류 목록에 없는) 구분 목록."""
    new_cats = []
    for op in ops:
        if op["action"] == "skip":
            continue
        cat = (op.get("data", {}).get("category_raw") or "").strip()
        if cat and cat not in categories and cat not in new_cats:
            new_cats.append(cat)
    return new_cats


def run_import(store, data):
    """POST /api/import/csv 본체. store(FacilityStore)의 DB·분류 목록·백업 관리자를 사용한다."""
    data = data or {}
    typ = str(data.get("type") or "").strip()
    if typ not in IMPORT_TYPES:
        raise ApiError(400, "type 값은 equipment, parts, logs 중 하나여야 합니다.")
    mode = str(data.get("mode") or "upsert").strip().lower()
    if mode not in ("upsert", "skip"):
        raise ApiError(400, "mode 값은 upsert 또는 skip 이어야 합니다.")
    dry_run = parse_bool(data.get("dry_run"), default=True)
    deduct_stock = parse_bool(data.get("deduct_stock"), default=True)
    csv_text = data.get("csv_text")
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ApiError(400, "CSV 내용(csv_text)이 비어 있습니다.")
    rows = parse_import_rows(csv_text, typ,
                             field_config=(store.current_equipment_fields()
                                           if (typ == "equipment" and hasattr(store, "current_equipment_fields"))
                                           else None))
    if not rows:
        raise ApiError(400, "CSV에 머리글 아래 자료 행이 없습니다.")

    db = store.db
    categories = store.current_categories()
    fields_cfg = store.current_equipment_fields() if hasattr(store, "current_equipment_fields") else default_equipment_fields()

    def build_plan():
        if typ == "equipment":
            errors, warnings, ops = plan_equipment_import(db, rows, mode, categories, field_config=fields_cfg)
            new_cats = _new_equipment_categories(ops, categories)
        elif typ == "parts":
            errors, warnings, ops = plan_parts_import(db, rows, mode)
            new_cats = []
        else:
            errors, warnings, ops = plan_logs_import(db, rows, mode, deduct_stock)
            new_cats = []
        return {"total_rows": len(rows), "errors": errors, "warnings": warnings, "ops": ops,
                "new_categories": new_cats}

    if dry_run:
        plan = build_plan()
        return import_result(typ, mode, True, plan)

    with db.tx() as c:
        plan = build_plan()
        ops = plan["ops"]
        if not ops:
            raise ApiError(
                400, "가져올 수 있는 유효한 행이 없습니다. 오류 메시지를 확인해 주세요.",
                {"errors": plan["errors"], "warnings": plan["warnings"], "error_count": len(plan["errors"]),
                 "to_insert": 0, "to_update": 0, "to_skip": 0, "valid_count": 0},
            )
        if typ == "equipment":
            applied = apply_equipment_import(c, ops)
        elif typ == "parts":
            applied = apply_parts_import(c, ops)
        else:
            applied = apply_logs_import(c, ops, deduct_stock)

    # v1.2 — 목록에 없던 새 구분은 등록 성공 후 설정에 자동 추가
    categories_added = []
    new_cats = plan.get("new_categories") or []
    if new_cats:
        mgr = getattr(store, "backup_manager", None)
        if mgr is not None:
            categories_added = mgr.add_categories(new_cats)
    store._notify_change()
    result = import_result(typ, mode, False, plan, applied)
    result["categories_added"] = categories_added
    result["categories"] = store.current_categories()
    mgr = getattr(store, "backup_manager", None)
    result["backup_requested"] = bool(mgr is not None and (mgr.settings.get("backup_dir") or "").strip())
    return result


# ======================================================================
#  도메인 CSV 내보내기 (GET /api/export/csv)
# ======================================================================

def export_payload(db, typ, log_select, field_config=None):
    if typ == "equipment":
        rows = db.query_all(
            "SELECT e.*, p.name AS parent_name FROM equipment e LEFT JOIN equipment p ON p.id=e.parent_id ORDER BY e.id"
        )
        cfg = _fields_cfg(field_config)
        cols = equipment_export_columns(cfg)
        header = [c["header"] for c in cols]
        data = []
        for r in rows:
            try:
                cf = json.loads(r["custom_fields"]) if r["custom_fields"] else {}
            except (ValueError, TypeError, KeyError, IndexError):
                cf = {}
            if not isinstance(cf, dict):
                cf = {}
            row = []
            for c in cols:
                key = c["key"]
                if key.startswith("cf::"):
                    row.append(cf.get(key[4:], ""))
                elif key == "parent_name":
                    row.append(r["parent_name"] or "")
                else:
                    row.append(r[key])
            data.append(row)
        return header, data, "설비목록.csv"
    if typ == "parts":
        rows = db.query_all(
            "SELECT p.*, e.name AS equipment_name FROM parts p LEFT JOIN equipment e ON e.id=p.equipment_id ORDER BY p.id"
        )
        header = ["번호", "부품명", "구분", "규격", "연결 설비", "설치 수량", "재고 수량", "최소 재고",
                  "재고 상태", "부족 수량", "보관 위치", "비고"]
        data = []
        for r in rows:
            low = part_is_low(r)
            data.append([
                r["id"], r["name"], r["category"], r["spec"], r["equipment_name"] or "", r["installed_qty"],
                r["stock_qty"], r["min_stock"], "부족" if low else "정상",
                max(int(r["min_stock"]) - int(r["stock_qty"]), 0) if low else 0, r["location"], r["notes"],
            ])
        return header, data, "부품재고.csv"
    if typ == "logs":
        rows = db.query_all(log_select + " ORDER BY l.work_date DESC, l.id DESC")
        header = ["번호", "작업일", "작업 구분", "설비명", "작업자", "작업 내용", "사용 부품", "사용 수량", "비고", "기록 시각"]
        data = [[
            r["id"], r["work_date"], r["work_type"], r["equipment_name"] or "", r["worker"], r["description"],
            r["part_name"] or "", r["part_qty_used"], r["notes"], r["created_at"],
        ] for r in rows]
        return header, data, "유지보수이력.csv"
    raise ApiError(400, "type 값은 equipment, parts, logs 중 하나여야 합니다.")
