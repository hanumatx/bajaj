from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import json
import re
import urllib.request


BAJAJ_URL = (
    "https://www.bajajgeneralinsurance.com/content/bagic/"
    "api.motor-get-vehicle-details.json"
)

# car vs bike presets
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
        "productCode": "1802",  # adjust if Network shows different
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


def bajaj_lookup(reg: str, kind: str = "car") -> dict:
    kind = (kind or "car").lower()
    if kind not in PRESETS:
        kind = "car"
    p = PRESETS[kind]
    reg_fmt = format_reg(reg)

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

    form = urllib.parse.urlencode(body).encode()
    req = urllib.request.Request(
        BAJAJ_URL,
        data=form,
        method="POST",
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": p["referer"],
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-IN,en;q=0.9",
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://www.bajajgeneralinsurance.com",
        },
    )
    with urllib.request.urlopen(req, timeout=40) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}
        return {
            "ok": True,
            "reg": normalize(reg),
            "reg_fmt": reg_fmt,
            "type": kind,
            "vehicleTypeCode": p["vehicleTypeCode"],
            "productCode": p["productCode"],
            "data": data,
        }


import urllib.parse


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
        qs = parse_qs(urlparse(self.path).query)
        reg = (qs.get("reg") or qs.get("rc") or [""])[0].strip()
        kind = (qs.get("type") or qs.get("vehicle") or ["car"])[0].strip().lower()

        if not reg:
            self._json(400, {"ok": False, "error": "missing ?reg=UP42AL8182"})
            return

        try:
            result = bajaj_lookup(reg, kind)
            self._json(200, result)
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            self._json(502, {"ok": False, "error": str(e)})

    def _json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
