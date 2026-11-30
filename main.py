from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
import io
import json
import os
import random
import re
import time
import urllib.request
from urllib.error import HTTPError


BAJAJ_URL = (
    "https://www.bajajgeneralinsurance.com/content/bagic/"
    "api.motor-get-vehicle-details.json"
)
CLASSIFIER_URL = "https://lodi-alpha.vercel.app/"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

PRESETS = {
    "car": {
        "vehicleTypeCode": "22",
        "productCode": "1801",
        "planCode": "1801",
        "referer": (
            "https://www.bajajgeneralinsurance.com/motor-insurance/"
            "car-insurance/buy-online.html"
        ),
    },
    "bike": {
        "vehicleTypeCode": "21",
        "productCode": "1802",
        "planCode": "1802",
        "referer": (
            "https://www.bajajgeneralinsurance.com/motor-insurance/"
            "two-wheeler-insurance/buy-online.html"
        ),
    },
}


def normalize(reg: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", reg.upper())


def format_reg(reg: str) -> str:
    v = normalize(reg)
    m = re.fullmatch(r"([A-Z]{2})(\d{1,2})([A-Z]{1,3})(\d{1,4})", v)
    if not m:
        raise ValueError(f"Invalid registration: {reg}")
    rto = m.group(2).zfill(2)
    return f"{m.group(1)}-{rto}-{m.group(3)}-{m.group(4)}"


def _urlopen_with_retry(req: urllib.request.Request, timeout: int, retries: int = 1):
    for attempt in range(retries + 1):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except HTTPError as e:
            if e.code == 403 and attempt < retries:
                time.sleep(random.uniform(0.5, 1.1))
                continue
            raise


def _extract_kind_from_payload(payload) -> str | None:
    bike_tokens = ("bike", "two", "2w", "motorcycle", "scooter", "moped")
    car_tokens = ("car", "four", "4w", "lmv", "sedan", "suv", "hatchback")

    if isinstance(payload, dict):
        for k, v in payload.items():
            key_l = str(k).lower()
            if any(t in key_l for t in ("type", "category", "vehicle", "class", "kind")):
                found = _extract_kind_from_payload(v)
                if found:
                    return found
        for v in payload.values():
            found = _extract_kind_from_payload(v)
            if found:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _extract_kind_from_payload(item)
            if found:
                return found
    elif isinstance(payload, str):
        s = payload.lower()
        if any(t in s for t in bike_tokens):
            return "bike"
        if any(t in s for t in car_tokens):
            return "car"
    return None


def classify_vehicle(reg: str) -> str:
    reg_norm = normalize(reg)
    url = f"{CLASSIFIER_URL}?{urlencode({'reg_number': reg_norm})}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-IN,en;q=0.9",
            "Referer": CLASSIFIER_URL,
            "Origin": "https://lodi-alpha.vercel.app",
        },
    )
    try:
        with _urlopen_with_retry(req, timeout=20, retries=1) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = raw
            return _extract_kind_from_payload(parsed) or "car"
    except Exception:
        return "car"


def bajaj_lookup(reg: str, kind: str | None = None, auto_classify: bool = True) -> dict:
    reg_fmt = format_reg(reg)

    chosen_kind = (kind or "").strip().lower()
    if chosen_kind not in PRESETS:
        if auto_classify:
            chosen_kind = classify_vehicle(reg)
        else:
            chosen_kind = "car"

    p = PRESETS[chosen_kind]

    body = {
        "data": json.dumps(
            {
                "requestJson": {
                    "registrationNo": reg_fmt,
                    "imdCode": "55555557",
                    "subImdCode": "9906",
                    "vehicleTypeCode": p["vehicleTypeCode"],
                    "issuanceSource": "WebSales",
                    "productCode": p["productCode"],
                    "planCode": p["planCode"],
                    "locationCode": "9906",
                    "registrationNumberFormat": "S",
                    "usernameId": "WebSales",
                    "businessType": "RUV",
                    "cbmCode": "",
                    "dataSource": "",
                    "dmFlag": "",
                },
                "headerJson": {
                    "Content-Type": "application/json",
                    "BusinessCorelationId": "82d1ca45-7499-4002-b815-ae857eeb27b9",
                },
            },
            separators=(",", ":"),
        )
    }

    form = urlencode(body).encode()
    req = urllib.request.Request(
        BAJAJ_URL,
        data=form,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Referer": p["referer"],
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-IN,en;q=0.9",
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://www.bajajgeneralinsurance.com",
        },
    )

    with _urlopen_with_retry(req, timeout=40, retries=1) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}

    return {
        "ok": True,
        "reg": normalize(reg),
        "reg_fmt": reg_fmt,
        "type": chosen_kind,
        "vehicleTypeCode": p["vehicleTypeCode"],
        "productCode": p["productCode"],
        "data": data,
    }


def _handle_request(method: str, path: str, query_string: str):
    full_path = f"{path}?{query_string}" if query_string else path
    parsed = urlparse(full_path)
    qs = parse_qs(parsed.query)

    cors_headers = [
        ("Access-Control-Allow-Origin", "*"),
        ("Access-Control-Allow-Methods", "GET, OPTIONS"),
        ("Access-Control-Allow-Headers", "Content-Type"),
    ]

    if method == "OPTIONS":
        return 204, [("Content-Length", "0")] + cors_headers, b""

    if method != "GET":
        payload = json.dumps({"ok": False, "error": "method not allowed"}, ensure_ascii=False).encode("utf-8")
        return 405, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(payload)))] + cors_headers, payload

    reg = (qs.get("reg") or qs.get("rc") or qs.get("reg_number") or [""])[0].strip()
    raw_kind = (qs.get("type") or qs.get("vehicle") or [""])[0].strip().lower()
    kind = raw_kind if raw_kind in PRESETS else None

    if not reg:
        payload = json.dumps({"ok": False, "error": "missing query param: ?reg=UP42AL8182"}, ensure_ascii=False).encode("utf-8")
        return 400, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(payload)))] + cors_headers, payload

    try:
        result = bajaj_lookup(reg, kind, auto_classify=(kind is None))
        payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
        return 200, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(payload)))] + cors_headers, payload
    except ValueError as e:
        payload = json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8")
        return 400, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(payload)))] + cors_headers, payload
    except Exception as e:
        payload = json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8")
        return 502, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(payload)))] + cors_headers, payload


class handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        status, headers, body = _handle_request("GET", parsed.path, parsed.query)
        self.send_response(status)
        for k, v in headers:
            if k.lower() != "content-length":
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)


def app(environ, start_response):
    """WSGI entrypoint for gunicorn main:app."""
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/")
    query_string = environ.get("QUERY_STRING", "")
    status_code, headers, body = _handle_request(method, path, query_string)

    reason_map = {
        200: "200 OK",
        204: "204 No Content",
        400: "400 Bad Request",
        405: "405 Method Not Allowed",
        502: "502 Bad Gateway",
    }
    start_response(reason_map.get(status_code, f"{status_code} Status"), headers)
    return [body] if body else []


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), handler)
    print(f"Server started on port {port}")
    server.serve_forever()
