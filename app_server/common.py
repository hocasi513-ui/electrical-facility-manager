# -*- coding: utf-8 -*-
"""
전기 설비 관리 시스템 v1.2 — 공통 유틸리티
--------------------------------------------------------------------
- ApiError: 상태 코드 + 메시지(+추가 필드)를 담는 예외
- 날짜·숫자·문자열 파싱/검증 도우미
- 설비 분류(카테고리) 목록 정리/검증 도우미
- 이 PC 의 사내 LAN IPv4 주소 조회
- UTF-8 BOM CSV 바이트 생성
"""

from __future__ import annotations

import csv
import io
import re
import socket
from datetime import date, datetime

import secrets

from .config import (
    CATEGORY_MAX_COUNT,
    CATEGORY_MAX_LEN,
    CUSTOM_FIELD_KEY_PREFIX,
    CUSTOM_FIELD_LABEL_MAX_LEN,
    CUSTOM_FIELD_MAX_COUNT,
    CUSTOM_FIELD_OPTION_MAX_LEN,
    CUSTOM_FIELD_OPTIONS_MAX,
    CUSTOM_FIELD_TYPE_LABELS,
    CUSTOM_FIELD_TYPES,
    DATE_RE,
    EQUIPMENT_BUILTIN_FIELDS,
    EQUIPMENT_BUILTIN_KEYS,
    EQUIPMENT_CORE_FIELDS,
    PROTECTED_CATEGORIES,
)


class ApiError(Exception):
    def __init__(self, status, message, extra=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra or {}


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str():
    return date.today().isoformat()


def parse_date(value, label, allow_empty=True):
    if value is None:
        value = ""
    value = str(value).strip()
    if value == "":
        if allow_empty:
            return ""
        raise ApiError(400, "%s을(를) 입력하세요." % label)
    if not DATE_RE.match(value):
        raise ApiError(400, "%s은(는) YYYY-MM-DD 형식이어야 합니다." % label)
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ApiError(400, "%s 날짜가 올바르지 않습니다: %s" % (label, value))
    return value


def parse_int(value, label, default=0, minimum=None, maximum=None, allow_none=False):
    if value is None or value == "":
        if allow_none:
            return None
        return default
    if isinstance(value, bool):
        raise ApiError(400, "%s은(는) 숫자여야 합니다." % label)
    try:
        if isinstance(value, float):
            if not float(value).is_integer():
                raise ValueError
            n = int(value)
        else:
            s = str(value).strip().replace(",", "")
            if s == "":
                return None if allow_none else default
            n = int(s) if "." not in s else int(float(s))
    except (TypeError, ValueError):
        raise ApiError(400, "%s은(는) 숫자여야 합니다." % label)
    if minimum is not None and n < minimum:
        raise ApiError(400, "%s은(는) %s 이상이어야 합니다." % (label, minimum))
    if maximum is not None and n > maximum:
        raise ApiError(400, "%s은(는) %s 이하여야 합니다." % (label, maximum))
    return n


def parse_float(value, label, default=0.0, minimum=None, maximum=None):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ApiError(400, "%s은(는) 숫자여야 합니다." % label)
    try:
        n = float(str(value).strip())
    except (TypeError, ValueError):
        raise ApiError(400, "%s은(는) 숫자여야 합니다." % label)
    if minimum is not None and n < minimum:
        raise ApiError(400, "%s은(는) %s 이상이어야 합니다." % (label, minimum))
    if maximum is not None and n > maximum:
        raise ApiError(400, "%s은(는) %s 이하여야 합니다." % (label, maximum))
    return n


def parse_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off", ""):
        return False
    return default


def clean_str(value, max_len=2000):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        raise ApiError(400, "문자열 값이 필요합니다.")
    s = str(value).strip()
    if len(s) > max_len:
        s = s[:max_len]
    return s


def part_is_low(row):
    stock = int(row["stock_qty"] or 0)
    minimum = int(row["min_stock"] or 0)
    return (minimum > 0 and stock <= minimum) or stock <= 0


# ----------------------------------------------------------------------
#  설비 분류(카테고리) 목록 도우미 (v1.2)
# ----------------------------------------------------------------------

def sanitize_categories(raw):
    """설정 파일에서 읽은 분류 목록을 관대하게 정리한다 (오류를 내지 않음).

    목록이 아니면 None, 유효한 이름이 하나도 없으면 None 을 돌려준다.
    """
    if not isinstance(raw, (list, tuple)):
        return None
    out = []
    for item in raw:
        if not isinstance(item, str):
            continue
        name = item.strip()[:CATEGORY_MAX_LEN]
        if name and name not in out:
            out.append(name)
        if len(out) >= CATEGORY_MAX_COUNT:
            break
    return out or None


def validate_category_list(raw, current=None, usage=None):
    """PUT /api/categories 요청의 분류 목록을 검증하고 정리된 목록을 돌려준다.

    - 문자열 배열이어야 하고, 비어 있으면 안 된다.
    - 앞뒤 공백 제거·중복 제거, 이름은 40자 이하, 최대 100개.
    - 현재 목록에서 빠진 분류가 '기타'(보호 분류)이면 400,
      해당 분류를 쓰는 설비가 있으면 409 로 거부한다.
    """
    if not isinstance(raw, (list, tuple)):
        raise ApiError(400, "분류 목록(categories)은 문자열 배열이어야 합니다.")
    out = []
    for item in raw:
        if not isinstance(item, str):
            raise ApiError(400, "분류 이름은 문자열이어야 합니다.")
        name = item.strip()
        if not name:
            raise ApiError(400, "분류 이름은 비어 있을 수 없습니다.")
        if len(name) > CATEGORY_MAX_LEN:
            raise ApiError(400, "분류 이름은 %d자 이하여야 합니다: %s" % (CATEGORY_MAX_LEN, name[:CATEGORY_MAX_LEN] + "…"))
        if name not in out:
            out.append(name)
    if not out:
        raise ApiError(400, "설비 분류는 최소 1개 이상이어야 합니다.")
    if len(out) > CATEGORY_MAX_COUNT:
        raise ApiError(400, "설비 분류는 최대 %d개까지 등록할 수 있습니다." % CATEGORY_MAX_COUNT)

    current = list(current or [])
    usage = usage or {}
    removed = [c for c in current if c not in out]
    for name in removed:
        if name in PROTECTED_CATEGORIES:
            raise ApiError(400, "기본 분류 '%s'은(는) 삭제할 수 없습니다." % name)
        count = int(usage.get(name, 0) or 0)
        if count > 0:
            raise ApiError(
                409,
                "'%s' 분류는 설비 %d대에서 사용 중이라 삭제할 수 없습니다. 먼저 해당 설비의 분류를 바꿔 주세요." % (name, count),
                {"category": name, "in_use": count},
            )
    return out


# ----------------------------------------------------------------------
#  설비 항목(필드) 설정 도우미 (v1.3)
# ----------------------------------------------------------------------

def _norm_header_key(s):
    """머리글·항목 이름 비교용 정규화: 공백·앞뒤 별표 제거."""
    return re.sub(r"\s+", "", str(s if s is not None else "").replace("\ufeff", "")).strip("*")


def default_equipment_fields():
    """기본 설비 항목 설정 (모든 기본 항목 표시, 사용자 항목 없음)."""
    builtin = {}
    for d in EQUIPMENT_BUILTIN_FIELDS:
        builtin[d["key"]] = {"visible": bool(d.get("visible", True)), "label": d["label"]}
    return {"builtin": builtin, "custom": []}


def _builtin_def(key):
    for d in EQUIPMENT_BUILTIN_FIELDS:
        if d["key"] == key:
            return d
    return None


def _clean_field_label(raw):
    if raw is None:
        return ""
    if isinstance(raw, (dict, list, tuple)):
        raise ApiError(400, "항목 이름은 문자열이어야 합니다.")
    return str(raw).strip()


def sanitize_equipment_fields(raw):
    """설정 파일에서 읽은 항목 설정을 관대하게 정리한다 (오류를 내지 않음).

    잘못된 값은 기본값으로 되돌리고, 알 수 없는 사용자 항목은 버린다.
    """
    out = default_equipment_fields()
    if not isinstance(raw, dict):
        return out
    builtin_raw = raw.get("builtin")
    if isinstance(builtin_raw, dict):
        for key in EQUIPMENT_BUILTIN_KEYS:
            item = builtin_raw.get(key)
            if isinstance(item, bool):
                out["builtin"][key]["visible"] = item
            elif isinstance(item, dict):
                if "visible" in item:
                    out["builtin"][key]["visible"] = parse_bool(item.get("visible"), default=True)
                label = item.get("label")
                if isinstance(label, str) and label.strip() and len(label.strip()) <= CUSTOM_FIELD_LABEL_MAX_LEN:
                    out["builtin"][key]["label"] = label.strip()
    custom_raw = raw.get("custom")
    if isinstance(custom_raw, list):
        seen_keys, seen_labels = set(), set()
        for item in custom_raw:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            label = item.get("label")
            label = label.strip() if isinstance(label, str) else ""
            ftype = str(item.get("type") or "text").strip().lower()
            if not key or not key.startswith(CUSTOM_FIELD_KEY_PREFIX) or len(key) > 64:
                continue
            if not label or len(label) > CUSTOM_FIELD_LABEL_MAX_LEN:
                continue
            if key in seen_keys or _norm_header_key(label) in seen_labels:
                continue
            if ftype not in CUSTOM_FIELD_TYPES:
                ftype = "text"
            options = []
            if ftype == "select" and isinstance(item.get("options"), list):
                for opt in item["options"]:
                    if isinstance(opt, (str, int, float)) and not isinstance(opt, bool):
                        s = str(opt).strip()[:CUSTOM_FIELD_OPTION_MAX_LEN]
                        if s and s not in options:
                            options.append(s)
                        if len(options) >= CUSTOM_FIELD_OPTIONS_MAX:
                            break
            out["custom"].append({
                "key": key, "label": label, "type": ftype, "options": options,
                "visible": parse_bool(item.get("visible"), default=True), "custom": True,
            })
            seen_keys.add(key)
            seen_labels.add(_norm_header_key(label))
            if len(out["custom"]) >= CUSTOM_FIELD_MAX_COUNT:
                break
    return out


def _reserved_label_keys(builtin_labels):
    """사용자 항목 이름으로 쓸 수 없는 예약 이름(정규화) 집합."""
    reserved = set()
    core_headers = ("설비코드", "설비명", "구분", "상위설비코드", "상태")
    for h in core_headers:
        reserved.add(_norm_header_key(h))
    for c in EQUIPMENT_CORE_FIELDS:
        reserved.add(_norm_header_key(c["label"]))
    for d in EQUIPMENT_BUILTIN_FIELDS:
        reserved.add(_norm_header_key(d["label"]))
        reserved.add(_norm_header_key(d["import_header"]))
        reserved.add(_norm_header_key(d["export_header"]))
    for lab in builtin_labels or []:
        reserved.add(_norm_header_key(lab))
    return reserved


def validate_equipment_fields(data, current=None):
    """PUT /api/fields 요청을 검증해 정리된 항목 설정을 돌려준다.

    허용 본문:
      {"builtin": {"location": {"visible": false, "label": "설치위치"}, ...},
       "custom": [{"key": "cf_...", "label": "제조사", "type": "text", "options": [...], "visible": true}, ...]}
    - builtin: 일부 키만 보내도 되며, 보낸 키만 갱신한다. (true/false 또는 {visible,label})
    - custom: 보내면 목록 전체를 교체한다. key 가 없으면 새로 생성한다.
    """
    if not isinstance(data, dict):
        raise ApiError(400, "요청 본문은 JSON 객체여야 합니다.")
    cur = sanitize_equipment_fields(current)
    out = {
        "builtin": {k: {"visible": bool(v["visible"]), "label": v["label"]} for k, v in cur["builtin"].items()},
        "custom": [dict(c) for c in cur["custom"]],
    }

    # ---- 1) 기본 항목 표시/숨김·이름 ----
    builtin_in = data.get("builtin")
    if builtin_in is not None:
        if not isinstance(builtin_in, dict):
            raise ApiError(400, "builtin 항목은 JSON 객체여야 합니다.")
        for key, val in builtin_in.items():
            if key not in EQUIPMENT_BUILTIN_KEYS:
                raise ApiError(400, "알 수 없는 기본 항목입니다: %s" % key)
            if isinstance(val, bool):
                out["builtin"][key]["visible"] = val
            elif isinstance(val, dict):
                if "visible" in val:
                    out["builtin"][key]["visible"] = parse_bool(val.get("visible"), default=out["builtin"][key]["visible"])
                if "label" in val:
                    label = _clean_field_label(val.get("label"))
                    if not label:
                        raise ApiError(400, "항목 이름은 비어 있을 수 없습니다.")
                    if len(label) > CUSTOM_FIELD_LABEL_MAX_LEN:
                        raise ApiError(400, "항목 이름은 %d자 이하여야 합니다." % CUSTOM_FIELD_LABEL_MAX_LEN)
                    out["builtin"][key]["label"] = label
            else:
                raise ApiError(400, "'%s' 설정은 true/false 또는 {visible, label} 형식이어야 합니다." % key)

    # 기본 항목 이름끼리 겹치지 않도록 검사 (핵심 항목 이름과도 겹치면 안 됨)
    core_reserved = set()
    for c in EQUIPMENT_CORE_FIELDS:
        core_reserved.add(_norm_header_key(c["label"]))
    for h in ("설비코드", "설비명", "구분", "상위설비코드", "상태"):
        core_reserved.add(_norm_header_key(h))
    seen_builtin = {}
    for key in EQUIPMENT_BUILTIN_KEYS:
        label = out["builtin"][key]["label"]
        norm = _norm_header_key(label)
        if not norm:
            raise ApiError(400, "항목 이름은 비어 있을 수 없습니다.")
        if norm in core_reserved:
            raise ApiError(400, "'%s'은(는) 기본 핵심 항목 이름이라 항목 이름으로 쓸 수 없습니다." % label)
        if norm in seen_builtin:
            raise ApiError(400, "항목 이름 '%s'이(가) 다른 기본 항목과 겹칩니다." % label)
        seen_builtin[norm] = key

    # ---- 2) 사용자 항목 목록 (보내면 전체 교체) ----
    if "custom" in data:
        custom_in = data.get("custom")
        if custom_in is None:
            custom_in = []
        if not isinstance(custom_in, list):
            raise ApiError(400, "custom 항목은 배열이어야 합니다.")
        if len(custom_in) > CUSTOM_FIELD_MAX_COUNT:
            raise ApiError(400, "사용자 항목은 최대 %d개까지 등록할 수 있습니다." % CUSTOM_FIELD_MAX_COUNT)
        reserved = set(core_reserved) | set(seen_builtin.keys())
        for d in EQUIPMENT_BUILTIN_FIELDS:
            reserved.add(_norm_header_key(d["import_header"]))
            reserved.add(_norm_header_key(d["export_header"]))
        # 같은 요청에서 이름이 바뀐 기본 항목의 예전 이름은 예약어에서 빼 준다
        for d in EQUIPMENT_BUILTIN_FIELDS:
            old_norm = _norm_header_key(d["label"])
            if old_norm not in seen_builtin:
                reserved.discard(old_norm)
        used_keys = set()
        used_labels = {}
        new_custom = []
        for idx, raw in enumerate(custom_in):
            if not isinstance(raw, dict):
                raise ApiError(400, "사용자 항목은 JSON 객체여야 합니다. (%d번째)" % (idx + 1))
            label = _clean_field_label(raw.get("label"))
            if not label:
                raise ApiError(400, "항목 이름을 입력하세요. (%d번째 항목)" % (idx + 1))
            if len(label) > CUSTOM_FIELD_LABEL_MAX_LEN:
                raise ApiError(400, "항목 이름은 %d자 이하여야 합니다: %s" % (CUSTOM_FIELD_LABEL_MAX_LEN, label[:CUSTOM_FIELD_LABEL_MAX_LEN] + "…"))
            norm = _norm_header_key(label)
            if norm in reserved:
                raise ApiError(400, "'%s'은(는) 기본 항목 이름과 겹쳐 사용자 항목 이름으로 쓸 수 없습니다." % label)
            if norm in used_labels:
                raise ApiError(400, "사용자 항목 이름 '%s'이(가) 중복되었습니다." % label)
            ftype = str(raw.get("type") or "text").strip().lower()
            if ftype not in CUSTOM_FIELD_TYPES:
                raise ApiError(400, "입력 형식은 %s 중 하나여야 합니다." % " / ".join(CUSTOM_FIELD_TYPES))
            options = []
            if ftype == "select":
                opts_in = raw.get("options")
                if isinstance(opts_in, str):
                    opts_in = opts_in.split(",")
                if opts_in is None:
                    opts_in = []
                if not isinstance(opts_in, list):
                    raise ApiError(400, "선택목록 항목(options)은 배열이어야 합니다.")
                for opt in opts_in:
                    if isinstance(opt, bool) or not isinstance(opt, (str, int, float)):
                        raise ApiError(400, "선택목록 값은 문자열이어야 합니다.")
                    s = str(opt).strip()
                    if not s:
                        continue
                    if len(s) > CUSTOM_FIELD_OPTION_MAX_LEN:
                        raise ApiError(400, "선택목록 값은 %d자 이하여야 합니다: %s" % (CUSTOM_FIELD_OPTION_MAX_LEN, s[:CUSTOM_FIELD_OPTION_MAX_LEN] + "…"))
                    if s not in options:
                        options.append(s)
                if not options:
                    raise ApiError(400, "'%s' 선택목록에는 항목이 최소 1개 있어야 합니다." % label)
                if len(options) > CUSTOM_FIELD_OPTIONS_MAX:
                    raise ApiError(400, "선택목록 항목은 최대 %d개까지입니다." % CUSTOM_FIELD_OPTIONS_MAX)
            elif "options" in raw and raw.get("options") not in (None, []):
                # 텍스트/숫자/날짜 형식에는 선택목록 값이 필요 없으므로 무시한다
                options = []

            key = raw.get("key")
            key = str(key).strip() if key is not None else ""
            if key:
                if not re.match(r"^cf_[a-z0-9_]{1,60}$", key):
                    raise ApiError(400, "사용자 항목 키가 올바르지 않습니다: %s" % key)
                if key in used_keys:
                    raise ApiError(400, "사용자 항목 키가 중복되었습니다: %s" % key)
            else:
                key = CUSTOM_FIELD_KEY_PREFIX + secrets.token_hex(4)
                while key in used_keys or any(c["key"] == key for c in cur["custom"]):
                    key = CUSTOM_FIELD_KEY_PREFIX + secrets.token_hex(4)
            visible = parse_bool(raw.get("visible"), default=True) if "visible" in raw else True
            new_custom.append({
                "key": key, "label": label, "type": ftype, "options": options,
                "visible": bool(visible), "custom": True,
            })
            used_keys.add(key)
            used_labels[norm] = key
        out["custom"] = new_custom

    return out


def equipment_fields_list_fields(fields):
    """설정 dict → 화면용 목록들 (builtin_fields, fields)."""
    fields = sanitize_equipment_fields(fields)
    core = [{"key": c["key"], "label": c["label"], "required": True, "custom": False} for c in EQUIPMENT_CORE_FIELDS]
    builtin = []
    for d in EQUIPMENT_BUILTIN_FIELDS:
        key = d["key"]
        st = fields["builtin"].get(key) or {}
        builtin.append({
            "key": key,
            "label": st.get("label") or d["label"],
            "default_label": d["label"],
            "visible": bool(st.get("visible", True)),
            "import_header": d["import_header"],
            "export_header": d["export_header"],
            "type": "date" if key in ("last_inspected", "next_inspection") else "text",
            "custom": False,
        })
    custom = []
    for c in fields["custom"]:
        custom.append({
            "key": c["key"], "label": c["label"], "type": c["type"],
            "type_label": CUSTOM_FIELD_TYPE_LABELS.get(c["type"], c["type"]),
            "options": list(c.get("options") or []), "visible": bool(c.get("visible", True)),
            "custom": True,
        })
    return core, builtin, custom


def equipment_fields_info(fields):
    """GET /api/fields 응답 본문."""
    core, builtin, custom = equipment_fields_list_fields(fields)
    return {
        "ok": True,
        "core_fields": core,
        "builtin_fields": builtin,
        "custom_fields": custom,
        "fields": builtin + custom,
    }


def get_lan_ips():
    """이 PC의 사내 LAN IPv4 주소 목록 (사설 IP 우선 정렬)."""
    ips = []

    # 1) 라우팅 테이블 조회 (UDP connect 는 패킷을 보내지 않음)
    for target in ("8.8.8.8", "192.168.0.1", "10.255.255.255"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.3)
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
        except OSError:
            pass
        finally:
            sock.close()

    # 2) 호스트 이름으로 해석되는 주소
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    def rank(ip):
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if re.match(r"^172\.(1[6-9]|2\d|3[01])\.", ip):
            return 2
        return 3

    ips.sort(key=rank)
    return ips


def csv_bytes(header, rows):
    """UTF-8 BOM 포함 CSV (엑셀에서 한글 깨짐 방지), CRLF 줄바꿈."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
