from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, urlencode
import json
import re
import urllib.request


BAJAJ_URL = (
    "https://www.bajajgeneralinsurance.com/content/bagic/"
    "api.motor-get-vehicle-details.json"
)
CLASSIFIER_URL = "https://lodi-alpha.vercel.app/"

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


def _extract_kind_from_payload(payload) -> str | None:
    """Recursively look for a car/bike/two-wheeler/four-wheeler hint in JSON or text."""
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


def classify_vehicle(reg: str) -> tuple[str, dict | None]:
    """Call external vehicle classifier API and return ('car'|'bike', raw_dict_or_None)."""
    reg_norm = normalize(reg)
    url = f"{CLASSIFIER_URL}?{urlencode({'reg_number': reg_norm})}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = {"raw_text": raw}
            detected = _extract_kind_from_payload(parsed) or "car"
            return detected, parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return "car", None


def _clean_vehicle_data(raw_clf: dict | None, unmasked_engine: str, unmasked_chassis: str) -> dict:
    """Build clean vehicle object without duplicate nested raw or owner_count/owner_serial duplicates."""
    if not isinstance(raw_clf, dict):
        return {
            "engine_no": unmasked_engine or None,
            "chassis_no": unmasked_chassis or None,
        }

    # Drop nested duplicate 'raw' and redundant duplicate keys
    drop_keys = {
        "raw",
        "response_code",
        "response_message",
        "status",
        "reg_number",
        "owner_count",
        "vehicle_type",
        "show_full_rc_btn",
        "model_id",
        "model_image",
        "model_engine",
        "model_mileage",
        "model_rating",
        "model_price",
    }

    cleaned = {k: v for k, v in raw_clf.items() if k not in drop_keys}

    if unmasked_engine:
        cleaned["engine_no"] = unmasked_engine
    if unmasked_chassis:
        cleaned["chassis_no"] = unmasked_chassis

    return cleaned


def _clean_bajaj_data(bajaj_raw) -> dict:
    """Extract non-duplicate Bajaj metadata, IIB summary, and first RTA location."""
    if not isinstance(bajaj_raw, dict):
        return {"raw": bajaj_raw}

    resp_json = bajaj_raw.get("responseJson") if isinstance(bajaj_raw.get("responseJson"), dict) else {}
    vdetails = resp_json.get("vehicleDetails") if isinstance(resp_json.get("vehicleDetails"), dict) else {}
    iib = resp_json.get("iibResponse") if isinstance(resp_json.get("iibResponse"), dict) else {}
    rta_list = resp_json.get("rtaLocationList") if isinstance(resp_json.get("rtaLocationList"), list) else []

    policy_details = iib.get("policyDetails") if isinstance(iib.get("policyDetails"), dict) else {}
    claim_details = iib.get("claimDetails") if isinstance(iib.get("claimDetails"), dict) else {}
    offence_details = iib.get("offenceDetails") if isinstance(iib.get("offenceDetails"), dict) else {}
    iib_err = iib.get("applicationError") if isinstance(iib.get("applicationError"), dict) else {}

    return {
        "referenceId": resp_json.get("referenceId"),
        "isIIBEnabled": resp_json.get("isIIBEnabled"),
        "vehicleMakeCode": vdetails.get("vehicleMake"),
        "vehicleModelCode": vdetails.get("vehicleModel"),
        "vehicleSubTypeCode": vdetails.get("vehicleSubType"),
        "yearOfManufacture": vdetails.get("yearOfManufacture"),
        "vehicleGVW": vdetails.get("vehicleGVW"),
        "mailingPINCode": vdetails.get("mailingPINCode"),
        "iib": {
            "referenceNo": iib.get("referenceNo"),
            "errorCode": iib_err.get("errorCode"),
            "errorDescription": iib_err.get("errorDescription"),
            "policyMessage": policy_details.get("policyOutputMessage"),
            "claimMessage": claim_details.get("claimOutputMessage"),
            "offenceStatus": offence_details.get("offenceOutputStatus"),
            "offenceMessage": offence_details.get("offenceOutputMessage"),
        },
        "rtaLocation": rta_list[0] if rta_list else None,
    }


def bajaj_lookup(reg: str, kind: str | None = None, auto_classify: bool = True) -> dict:
    reg_fmt = format_reg(reg)
    raw_clf = None

    chosen_kind = (kind or "").strip().lower()
    if chosen_kind not in PRESETS:
        if auto_classify:
            chosen_kind, raw_clf = classify_vehicle(reg)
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
            bajaj_parsed = json.loads(raw)
        except Exception:
            bajaj_parsed = {"raw": raw}

    vdetails = (
        bajaj_parsed.get("responseJson", {}).get("vehicleDetails", {})
        if isinstance(bajaj_parsed, dict)
        else {}
    )
    unmasked_engine = (vdetails.get("engineNo") or "").strip()
    unmasked_chassis = (vdetails.get("chassisNo") or "").strip()

    vehicle_clean = _clean_vehicle_data(raw_clf, unmasked_engine, unmasked_chassis)
    if vdetails.get("rtoLocation") and not vehicle_clean.get("rto"):
        vehicle_clean["rto"] = vdetails.get("rtoLocation")

    return {
        "ok": True,
        "reg": normalize(reg),
        "reg_fmt": reg_fmt,
        "type": chosen_kind,
        "vehicleTypeCode": p["vehicleTypeCode"],
        "productCode": p["productCode"],
        "vehicle": vehicle_clean,
        "bajaj": _clean_bajaj_data(bajaj_parsed),
    }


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
        raw_kind = (qs.get("type") or qs.get("vehicle") or [""])[0].strip().lower()
        kind = raw_kind if raw_kind in PRESETS else None

        if not reg:
            self._json(400, {"ok": False, "error": "missing ?reg=UP42AL8182"})
            return

        try:
            result = bajaj_lookup(reg, kind, auto_classify=(kind is None))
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
