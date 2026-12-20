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

from .config import (
    CATEGORY_MAX_COUNT,
    CATEGORY_MAX_LEN,
    DATE_RE,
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
