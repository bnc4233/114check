import base64
import hashlib
import hmac
import ipaddress
import json
import time
import urllib.error
import urllib.request

NAVER_AD_BASE_URL = "https://api.searchad.naver.com"


class NaverAdApiError(Exception):
    """Raised when the Naver Search Ads API returns an error or invalid response."""

    def __init__(self, message, status_code=400, naver_code=None):
        super().__init__(message)
        self.status_code = status_code
        self.naver_code = naver_code


def build_signature(timestamp_ms, method, uri, secret_key):
    """Generates the HMAC-SHA256 Base64 signature required by Naver Search Ads API."""
    message = f"{timestamp_ms}.{method.upper()}.{uri}"
    digest = hmac.new(
        secret_key.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_headers(method, uri, creds):
    """Builds authentication headers for a Naver Search Ads API request."""
    timestamp_ms = str(int(time.time() * 1000))
    signature = build_signature(timestamp_ms, method, uri, creds["secret_key"])
    return {
        "Content-Type": "application/json; charset=UTF-8",
        "X-Timestamp": timestamp_ms,
        "X-API-KEY": creds["api_key"],
        "X-Customer": str(creds["customer_id"]),
        "X-Signature": signature,
    }


def validate_ip_address(ip_str):
    """Validates IPv4/IPv6 string and rejects loopback/unspecified placeholders."""
    cleaned = (ip_str or "").strip()
    if not cleaned:
        raise NaverAdApiError("유효한 IP 주소가 비어 있습니다.", status_code=400)
    try:
        ip_obj = ipaddress.ip_address(cleaned)
    except ValueError:
        raise NaverAdApiError(f"올바른 IP 주소 형식이 아닙니다: {cleaned}", status_code=400)

    if ip_obj.is_loopback or ip_obj.is_unspecified:
        raise NaverAdApiError(f"내부 테스트 IP({cleaned})는 네이버에 등록할 수 없습니다.", status_code=400)
    return str(ip_obj)


def _translate_naver_error(status_code, body_text):
    """Converts Naver Search Ads error JSON into a concise Korean message and code."""
    naver_code = None
    detail = body_text
    try:
        err_json = json.loads(body_text) if body_text else {}
        naver_code = err_json.get("code")
        title = err_json.get("title") or err_json.get("detail") or err_json.get("message")
        if title:
            detail = title
    except Exception:
        pass

    code_messages = {
        5501: "유효하지 않은 노출제한 ID입니다.",
        5502: "차단 메모는 최대 25자까지만 입력할 수 있습니다.",
        5503: "이미 네이버 광고 노출 제한 목록에 등록된 IP입니다.",
    }
    if naver_code in code_messages:
        return code_messages[naver_code], naver_code
    if status_code in (401, 403):
        return f"네이버 API 인증 실패 (Customer ID / API Key / Secret Key 확인 필요): {detail}", naver_code
    return f"네이버 API 요청 오류 ({status_code}): {detail}", naver_code


def naver_api_request(method, uri, creds, payload=None, timeout=10):
    """Executes a signed HTTP request against the Naver Search Ads REST API."""
    if not creds or not creds.get("customer_id") or not creds.get("api_key") or not creds.get("secret_key"):
        raise NaverAdApiError("네이버 검색광고 API 키가 설정되지 않았습니다.", status_code=400)

    url = f"{NAVER_AD_BASE_URL}{uri}"
    headers = build_headers(method, uri, creds)
    body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method.upper())

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        msg, naver_code = _translate_naver_error(e.code, err_body)
        raise NaverAdApiError(msg, status_code=e.code, naver_code=naver_code)
    except urllib.error.URLError as e:
        raise NaverAdApiError(f"네이버 API 서버 연결 실패: {e.reason}", status_code=502)


def list_excluded_ips(creds):
    """Fetches all IP exclusions currently registered on the Naver Search Ads account."""
    res = naver_api_request("GET", "/tool/ip-exclusions", creds)
    return res if isinstance(res, list) else []


def exclude_ip(creds, ip_address, memo=""):
    """Registers an IP address to Naver Search Ads IP exclusions (max 25-char memo)."""
    valid_ip = validate_ip_address(ip_address)
    safe_memo = (memo or "").strip()[:25]
    payload = {
        "filterIp": valid_ip,
        "memo": safe_memo,
    }
    try:
        created = naver_api_request("POST", "/tool/ip-exclusions", creds, payload=payload)
        return {"item": created, "already_excluded": False}
    except NaverAdApiError as e:
        if e.naver_code == 5503:
            existing_items = list_excluded_ips(creds)
            matched = next((it for it in existing_items if it.get("filterIp") == valid_ip), None)
            return {
                "item": matched or {"filterIp": valid_ip, "memo": safe_memo},
                "already_excluded": True,
            }
        raise


def unexclude_ip(creds, ip_filter_id):
    """Removes an IP exclusion entry by its Naver ipFilterId."""
    clean_id = str(ip_filter_id or "").strip()
    if not clean_id:
        raise NaverAdApiError("삭제할 노출제한 ID(ipFilterId)가 없습니다.", status_code=400)
    naver_api_request("DELETE", f"/tool/ip-exclusions/{clean_id}", creds)
    return True
