"""집지킴이 엔진: 전·월세 계약을 '계약 전 → 계약일 → 잔금일 → 다음 날 0시'까지 따라가며 점검한다.

모든 계산은 규칙 기반이라 같은 입력에는 항상 같은 결과가 나온다.
금액 단위는 만원이다.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any

ENGINE_VERSION = "1.1.0"

DISCLAIMER = (
    "이 결과는 입력하신 자료만으로 계산한 참고용 점검입니다. 법률 자문이 아니며, "
    "계약 전 대한법률구조공단(132)이나 전세피해지원센터(1533-8119) 상담을 권합니다."
)

# ---------------------------------------------------------------------------
# 1. 소액임차인 최우선변제 기준표
#    적용 기준일은 '계약일'이 아니라 '가장 먼저 설정된 담보물권(근저당 등)의 설정일'이다.
#    (주택임대차보호법 시행령 제10조·제11조 및 각 개정 부칙)
# ---------------------------------------------------------------------------
REGION_LABELS = {
    "서울": "서울특별시",
    "과밀": "수도권 과밀억제권역(서울 제외)·세종·용인·화성·김포",
    "광역": "광역시(군 지역 제외)·안산·광주(경기)·파주·이천·평택",
    "기타": "그 밖의 지역",
}

# (시행일, {권역: (보증금 상한, 최우선변제 한도)})
PRIORITY_ERAS: list[tuple[date, dict[str, tuple[int, int]]]] = [
    (date(2023, 2, 21), {"서울": (16500, 5500), "과밀": (14500, 4800), "광역": (8500, 2800), "기타": (7500, 2500)}),
    (date(2021, 5, 11), {"서울": (15000, 5000), "과밀": (13000, 4300), "광역": (7000, 2300), "기타": (6000, 2000)}),
    (date(2018, 9, 18), {"서울": (11000, 3700), "과밀": (10000, 3400), "광역": (6000, 2000), "기타": (5000, 1700)}),
]
OLDEST_ERA_START = PRIORITY_ERAS[-1][0]

_OVERCROWDED = ["인천", "의정부", "구리", "남양주", "하남", "고양", "수원", "성남", "안양", "부천",
                "광명", "과천", "의왕", "군포", "시흥", "세종", "용인", "화성", "김포"]
_METRO = ["부산", "대구", "대전", "울산", "광주", "안산", "파주", "이천", "평택"]


def classify_region(region: str) -> str:
    r = (region or "").replace(" ", "")
    if "서울" in r:
        return "서울"
    if "경기" in r and "광주" in r:
        return "광역"
    for k in _OVERCROWDED:
        if k in r:
            return "과밀"
    for k in _METRO:
        if k in r:
            return "광역"
    if "과밀" in r:
        return "과밀"
    if "광역" in r:
        return "광역"
    return "기타"


# ---------------------------------------------------------------------------
# 2. 공통 도구
# ---------------------------------------------------------------------------
_WEEKDAYS = "월화수목금토일"


def _parse_date(raw: str) -> date | None:
    s = (raw or "").strip()
    m = re.search(r"(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _fmt(d: date) -> str:
    return f"{d.isoformat()}({_WEEKDAYS[d.weekday()]})"


def _add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _parse_krw_amount(raw: str) -> int:
    """'1억 8,000만원', '금120,000,000원', '5500만원' → 만원."""
    s = raw.replace(",", "").replace(" ", "")
    total = 0
    m_eok = re.search(r"(\d+(?:\.\d+)?)억", s)
    if m_eok:
        total += int(round(float(m_eok.group(1)) * 10000))
        s = s[m_eok.end():]
    m_man = re.search(r"(\d+(?:\.\d+)?)만", s)
    if m_man:
        total += int(round(float(m_man.group(1))))
        return total
    m_chun = re.search(r"(\d)천", s)
    if m_chun and total > 0:
        return total + int(m_chun.group(1)) * 1000
    if total > 0:
        return total
    m_won = re.search(r"(\d+)", s)
    if m_won:
        val = int(m_won.group(1))
        return val // 10000 if val >= 100000 else val
    return 0


def _normalize_manwon(value: int, label: str, notes: list[str]) -> int:
    """원 단위로 들어온 값(예: 230000000)을 만원으로 바로잡는다."""
    if value is None:
        return 0
    if value >= 3_000_000:  # 300억 원 이상인 주택 보증금·시세는 현실적으로 없으므로 '원' 단위 입력으로 본다
        fixed = value // 10000
        notes.append(f"{label} {value:,}은 원 단위로 보여 {fixed:,}만 원으로 바꿔 계산했습니다.")
        return fixed
    return value


def _mask(text: str) -> str:
    """주민등록번호 형태는 결과에 남기지 않는다."""
    return re.sub(r"\d{6}\s*-\s*[\d*]{7}", "******-*******", text)


# ---------------------------------------------------------------------------
# 3. 등기부 읽기
# ---------------------------------------------------------------------------
_SECTION_PAT = re.compile(r"[【\[(]?\s*(표\s*제\s*부|갑\s*구|을\s*구)\s*[】\])]?")
_ENTRY_START = re.compile(r"^\s*(\d{1,3}(?:-\d{1,2})?)\s*(?:번)?\s+(?=\S)")
_LEGACY_LINE = re.compile(r"^\s*(갑\s*구|을\s*구)\s*(\d{1,3})\s*번\s*(.+)$")
_CANCEL_PAT = re.compile(r"(\d{1,3}(?:-\d{1,2})?)\s*번\s*[가-힣]*?(?:등기)?\s*말소")
_AMOUNT_PAT = re.compile(r"(?:채권최고액|전세금|청구금액|임차보증금|보증금)\s*금?\s*([\d,]+\s*원|[\d,.]+\s*억\s*(?:[\d,]+\s*만)?\s*원?|[\d,]+\s*만\s*원?)")
_DATE_PAT = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")

_PURPOSES = [
    ("임의경매", "임의경매개시결정"), ("강제경매", "강제경매개시결정"), ("경매개시", "경매개시결정"),
    ("가압류", "가압류"), ("압류", "압류"), ("가처분", "가처분"), ("가등기", "가등기"),
    ("임차권", "임차권등기"), ("근저당", "근저당권"), ("전세권", "전세권"),
    ("신탁", "신탁"), ("소유권이전", "소유권이전"), ("소유권보존", "소유권보존"),
]


def _purpose(text: str) -> str:
    for key, label in _PURPOSES:
        if key in text:
            return label
    return "기타"


def _split_entries(raw_text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    section = "표제부"
    current: dict[str, Any] | None = None
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        legacy = _LEGACY_LINE.match(stripped)
        if legacy:
            sec = "갑구" if "갑" in legacy.group(1) else "을구"
            current = {"section": sec, "no": legacy.group(2), "text": legacy.group(3).strip()}
            entries.append(current)
            continue
        sec_m = _SECTION_PAT.search(stripped)
        if sec_m and len(stripped) <= 40 and not _ENTRY_START.match(stripped):
            section = re.sub(r"\s", "", sec_m.group(1))
            current = None
            continue
        start = _ENTRY_START.match(stripped)
        if start and section in ("갑구", "을구"):
            current = {"section": section, "no": start.group(1), "text": stripped[start.end():].strip()}
            entries.append(current)
        elif current is not None:
            current["text"] += " " + stripped
    return entries


def parse_registry_text(raw_text: str) -> dict[str, Any]:
    """등기사항전부증명서 텍스트에서 '지금 살아 있는' 권리만 골라낸다."""
    text = (raw_text or "").strip()
    if not text:
        return {"error": "등기부 내용이 비어 있습니다. 인터넷등기소에서 열람한 내용을 그대로 붙여 넣어 주세요.", "risk_flags": []}

    addr_m = re.search(r"(?:소재지번|소재지|주소|부동산의\s*표시)\s*[:：]?\s*([^\n]+)", text)
    address = addr_m.group(1).strip() if addr_m else "확인 안 됨"

    entries = _split_entries(text)
    cancelled: set[tuple[str, str]] = set()
    for e in entries:
        for m in _CANCEL_PAT.finditer(e["text"]):
            cancelled.add((e["section"], m.group(1)))
            e["is_cancel_entry"] = True

    live: list[dict[str, Any]] = []
    for e in entries:
        if e.get("is_cancel_entry") or (e["section"], e["no"]) in cancelled:
            continue
        d_m = _DATE_PAT.search(e["text"])
        a_m = _AMOUNT_PAT.search(e["text"])
        live.append({
            "section": e["section"],
            "no": e["no"],
            "purpose": _purpose(e["text"]),
            "date": date(int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))).isoformat() if d_m else "",
            "amount_manwon": _parse_krw_amount(a_m.group(1)) if a_m else 0,
            "text": _mask(e["text"])[:160],
        })

    # 구조화된 항목이 하나도 없으면(메모처럼 적은 경우) 줄 단위로 훑는다
    if not live:
        for i, line in enumerate(text.splitlines(), 1):
            if "말소" in line or "해지" in line:
                continue
            p = _purpose(line)
            if p in ("기타", "소유권보존"):
                continue
            a_m = _AMOUNT_PAT.search(line)
            d_m = _DATE_PAT.search(line)
            live.append({
                "section": "을구" if p in ("근저당권", "전세권", "임차권등기") else "갑구",
                "no": str(i), "purpose": p,
                "date": date(int(d_m.group(1)), int(d_m.group(2)), int(d_m.group(3))).isoformat() if d_m else "",
                "amount_manwon": _parse_krw_amount(a_m.group(1)) if a_m else 0,
                "text": _mask(line.strip())[:160],
            })

    owner_matches = re.findall(r"(?:소유자|수탁자|공유자)\s*[:：]?\s*([^\s\n(,]+(?:\s?주식회사|\s?신탁)?)", text)
    owner = _mask(owner_matches[-1]) if owner_matches else "확인 안 됨"
    is_corp = bool(re.search(r"주식회사|\(주\)|법인|유한회사|유동화|투자회사|신탁", owner))

    ownership = [e for e in live if e["purpose"] in ("소유권이전", "소유권보존")]
    last_transfer_date = ownership[-1]["date"] if ownership else ""

    mortgages = [e for e in live if e["purpose"] == "근저당권"]
    jeonse_rights = [e for e in live if e["purpose"] == "전세권"]
    seizures = [e for e in live if e["purpose"] in ("압류", "가압류", "가처분", "가등기", "임의경매개시결정", "강제경매개시결정", "경매개시결정")]
    tenant_orders = [e for e in live if e["purpose"] == "임차권등기"]
    has_trust = any(e["purpose"] == "신탁" for e in live) or bool(re.search(r"수탁자", text) and not re.search(r"신탁\s*(?:등기)?\s*말소", text))

    total_mortgage = sum(m["amount_manwon"] for m in mortgages)
    total_jeonse = sum(j["amount_manwon"] for j in jeonse_rights)
    dated = sorted(m["date"] for m in mortgages + jeonse_rights if m["date"])
    first_lien_date = dated[0] if dated else ""

    flags: list[str] = []
    if seizures:
        flags.append("권리침해(" + ",".join(sorted({s["purpose"] for s in seizures})) + ")")
    if tenant_orders:
        flags.append("임차권등기_이전_세입자가_보증금을_못_받고_나감")
    if has_trust:
        flags.append("신탁등기")
    if total_mortgage:
        flags.append(f"선순위_근저당_{total_mortgage:,}만원")
    if total_jeonse:
        flags.append(f"선순위_전세권_{total_jeonse:,}만원")
    if is_corp:
        flags.append("법인_임대인")

    return {
        "address": address,
        "current_owner": owner,
        "is_corporate_owner": is_corp,
        "last_ownership_change_date": last_transfer_date,
        "is_trust": has_trust,
        "seizure_or_auction": [{"type": s["purpose"], "date": s["date"]} for s in seizures],
        "tenant_registration_orders": len(tenant_orders),
        "active_mortgages": [{"no": m["no"], "date": m["date"], "amount_manwon": m["amount_manwon"]} for m in mortgages],
        "total_prior_mortgage_manwon": total_mortgage,
        "total_prior_jeonse_right_manwon": total_jeonse,
        "first_lien_date": first_lien_date,
        "cancelled_entries_ignored": sorted(f"{s} {n}번" for s, n in cancelled),
        "risk_flags": flags,
        "how_read": "'N번 ○○말소'로 지워진 항목은 빼고, 남아 있는 권리만 셌습니다.",
        "not_visible_in_registry": [
            "임대인의 국세·지방세 체납 (계약 후 세무서·주민센터에서 '미납 국세·지방세 열람', 보증금 1,000만 원 초과 시 임대인 동의 없이 가능)",
            "다가구주택의 먼저 들어온 세입자 보증금 (주민센터 '확정일자 부여현황'·'전입세대확인서')",
            "위반건축물 여부 (정부24 건축물대장)",
        ],
    }


# ---------------------------------------------------------------------------
# 4. 계약일 등기부 vs 잔금일 등기부 비교
# ---------------------------------------------------------------------------
def compare_registry_snapshots(before_text: str, after_text: str) -> dict[str, Any]:
    """계약할 때 본 등기부와 잔금 직전에 다시 뗀 등기부를 비교해 그 사이 생긴 변화를 찾는다."""
    before = parse_registry_text(before_text)
    after = parse_registry_text(after_text)
    if before.get("error") or after.get("error"):
        return {"error": "두 시점의 등기부 내용이 모두 필요합니다. (before_text=계약 당시, after_text=잔금 직전)"}

    changes: list[dict[str, str]] = []

    if before["current_owner"] != after["current_owner"]:
        changes.append({
            "severity": "치명", "what": f"소유자가 '{before['current_owner']}'에서 '{after['current_owner']}'(으)로 바뀌었습니다.",
            "meaning": "계약한 상대가 더 이상 집주인이 아닐 수 있습니다. 새 소유자가 임대차를 승계하는지 서면으로 확인하기 전에는 잔금을 보내면 안 됩니다.",
        })

    b_keys = {(m["date"], m["amount_manwon"]) for m in before["active_mortgages"]}
    for m in after["active_mortgages"]:
        if (m["date"], m["amount_manwon"]) not in b_keys:
            changes.append({
                "severity": "치명", "what": f"새 근저당 {m['amount_manwon']:,}만 원이 {m['date'] or '날짜 미상'}에 설정됐습니다.",
                "meaning": "이 근저당은 내 보증금보다 앞섭니다. 대항력은 전입신고 다음 날 0시에 생기기 때문입니다.",
            })
    a_keys = {(m["date"], m["amount_manwon"]) for m in after["active_mortgages"]}
    for m in before["active_mortgages"]:
        if (m["date"], m["amount_manwon"]) not in a_keys:
            changes.append({
                "severity": "좋은 변화", "what": f"근저당 {m['amount_manwon']:,}만 원이 말소됐습니다.",
                "meaning": "선순위 채권이 줄었습니다. 말소 특약이 있었다면 이행된 것입니다.",
            })

    b_seiz = {(s["type"], s["date"]) for s in before["seizure_or_auction"]}
    for s in after["seizure_or_auction"]:
        if (s["type"], s["date"]) not in b_seiz:
            changes.append({
                "severity": "치명", "what": f"{s['type']}이(가) 새로 올라왔습니다({s['date'] or '날짜 미상'}).",
                "meaning": "집주인의 채무 문제가 드러난 것입니다. 보증보험 가입도 거절됩니다.",
            })

    if after["is_trust"] and not before["is_trust"]:
        changes.append({
            "severity": "치명", "what": "신탁등기가 새로 생겼습니다.",
            "meaning": "이제 집의 법적 소유자는 신탁회사입니다. 신탁회사 동의 없는 임대차는 보호받지 못합니다.",
        })
    if after["tenant_registration_orders"] > before["tenant_registration_orders"]:
        changes.append({
            "severity": "치명", "what": "임차권등기가 새로 올라왔습니다.",
            "meaning": "이 집에서 나간 세입자가 보증금을 돌려받지 못했다는 뜻입니다.",
        })

    fatal = [c for c in changes if c["severity"] == "치명"]
    if fatal:
        verdict = "잔금 보류"
        next_step = [
            "잔금을 보내지 마세요. 송금 전이면 아직 되돌릴 수 있습니다.",
            "중개사와 임대인에게 변동 사유를 문자·카카오톡 등 기록이 남는 방법으로 물어보세요.",
            "계약서에 '잔금일 다음 날까지 권리변동 금지' 특약이 있으면 그 조항으로 계약 해제와 계약금 반환을 요구할 수 있습니다.",
            "응하지 않으면 대한법률구조공단(132)에 바로 상담하세요.",
        ]
    elif changes:
        verdict = "진행 가능"
        next_step = ["불리한 변동은 없습니다. 잔금 후 같은 날 전입신고와 확정일자를 마치세요."]
    else:
        verdict = "변동 없음"
        next_step = ["계약 때와 같습니다. 잔금 후 같은 날 전입신고와 확정일자를 마치고, 다음 날 등기부를 한 번 더 확인하세요."]

    return {
        "verdict": verdict,
        "change_count": len(changes),
        "changes": changes,
        "next_step": next_step,
        "before_summary": {"owner": before["current_owner"], "mortgage_total_manwon": before["total_prior_mortgage_manwon"]},
        "after_summary": {"owner": after["current_owner"], "mortgage_total_manwon": after["total_prior_mortgage_manwon"]},
        "basis": ["주택임대차보호법 제3조 제1항: 대항력은 주택 인도와 전입신고를 마친 다음 날부터 생긴다"],
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# 5. 보증금 안전도
# ---------------------------------------------------------------------------
def evaluate_jeonse_safety(
    deposit_manwon: int,
    market_price_manwon: int,
    public_price_manwon: int = 0,
    prior_mortgage_manwon: int = 0,
    is_trust: bool = False,
    has_seizure: bool = False,
    is_illegal_building: bool = False,
    housing_type: str = "빌라/다세대",
    prior_tenant_deposits_manwon: int = 0,
) -> dict[str, Any]:
    """보증금이 집값·선순위 채권에 비해 안전한지, 보증보험에 들 수 있는지 계산한다."""
    notes: list[str] = []
    deposit = _normalize_manwon(deposit_manwon, "보증금", notes)
    market = _normalize_manwon(market_price_manwon, "매매 시세", notes)
    public = _normalize_manwon(public_price_manwon, "공시가격", notes)
    mortgage = max(_normalize_manwon(prior_mortgage_manwon, "선순위 근저당", notes), 0)
    prior_tenants = max(_normalize_manwon(prior_tenant_deposits_manwon, "선순위 임차보증금", notes), 0)

    if deposit <= 0:
        return {"error": "보증금을 알려 주세요. (예: 2억 3천만 원 → 23000)"}
    if market <= 0:
        return {"error": "매매 시세를 알려 주세요. 국토교통부 실거래가 공개시스템(rt.molit.go.kr)에서 같은 건물·비슷한 면적의 최근 거래가를 볼 수 있습니다."}

    senior = mortgage + prior_tenants
    combined = deposit + senior
    jeonse_ratio = round(deposit / market * 100, 1)
    combined_ratio = round(combined / market * 100, 1)

    is_apartment = "아파트" in housing_type
    if public > 0:
        hug_house_price = int(round(public * 1.4))
        hug_price_basis = f"공시가격 {public:,}만 원 × 140%"
    elif is_apartment:
        hug_house_price = market
        hug_price_basis = "아파트는 시세(KB시세 등)를 주택가격으로 봄 — 입력하신 매매 시세 사용"
    else:
        hug_house_price = 0
        hug_price_basis = "공시가격 미입력 — 보증보험 한도는 계산하지 못함"
    hug_limit = int(round(hug_house_price * 0.9)) if hug_house_price else 0
    hug_excess = max(0, combined - hug_limit) if hug_limit else 0
    senior_over_60 = bool(hug_house_price and senior > hug_house_price * 0.6)

    deductions: list[dict[str, Any]] = []

    def cut(points: int, reason: str) -> None:
        deductions.append({"points": -points, "reason": reason})

    if combined_ratio >= 90:
        cut(40, f"선순위 채권+보증금이 집값의 {combined_ratio}% — 집이 경매로 넘어가면 보증금을 다 받기 어렵습니다(깡통전세 구간).")
    elif combined_ratio >= 80:
        cut(28, f"선순위 채권+보증금이 집값의 {combined_ratio}% — 80%를 넘으면 낙찰가 하락 때 손실이 납니다.")
    elif combined_ratio >= 70:
        cut(14, f"선순위 채권+보증금이 집값의 {combined_ratio}% — 주의 구간(70~79%)입니다.")
    if hug_excess:
        cut(25, f"보증보험 한도 {hug_limit:,}만 원을 {hug_excess:,}만 원 넘습니다 — 전세보증금 반환보증 가입이 어렵습니다.")
    if senior_over_60:
        cut(10, "선순위 채권이 주택가격의 60%를 넘어 보증보험 심사에서 거절될 수 있습니다.")
    if mortgage:
        cut(10, f"내 보증금보다 앞서는 근저당 {mortgage:,}만 원이 있습니다.")
    if prior_tenants:
        cut(10, f"먼저 들어온 세입자 보증금 {prior_tenants:,}만 원이 내 보증금보다 앞섭니다.")
    if is_trust:
        cut(20, "신탁등기 물건 — 신탁회사(수탁자)의 서면 동의가 없으면 임대차가 보호받지 못합니다.")
    if has_seizure:
        cut(35, "압류·가압류·경매 등 권리침해 등기가 있습니다.")
    if is_illegal_building:
        cut(30, "위반건축물(또는 근린생활시설) — 전세대출과 보증보험이 거절됩니다.")
    if not is_apartment:
        cut(5, f"아파트가 아닌 주택({housing_type})은 시세 확인이 어려워 실제 집값이 입력값보다 낮을 수 있습니다.")

    score = max(0, 100 + sum(d["points"] for d in deductions))
    if has_seizure or is_illegal_building or score < 40:
        grade = "계약금지"
    elif score < 65:
        grade = "위험"
    elif score < 85:
        grade = "주의"
    else:
        grade = "안전"

    hug_eligible = bool(hug_limit) and not hug_excess and not has_seizure and not is_illegal_building and not senior_over_60
    safe_deposit_cap = max(0, hug_limit - senior) if hug_limit else 0

    return {
        "risk_grade": grade,
        "safety_score": score,
        "score_breakdown": deductions or [{"points": 0, "reason": "감점 요인이 없습니다."}],
        "jeonse_ratio_pct": jeonse_ratio,
        "combined_debt_ratio_pct": combined_ratio,
        "senior_claims_manwon": senior,
        "hug": {
            "house_price_basis": hug_price_basis,
            "limit_manwon": hug_limit,
            "excess_manwon": hug_excess,
            "likely_eligible": hug_eligible,
            "max_deposit_to_stay_insurable_manwon": safe_deposit_cap,
            "rule": "선순위 채권 + 보증금 ≤ 주택가격 × 90%. 빌라·다세대는 주택가격 = 공시가격 × 140% (그래서 '공시가의 126%'라고 부릅니다).",
        },
        "input_notes": notes,
        "basis": [
            "주택도시보증공사(HUG) 전세보증금반환보증 가입 기준: 담보인정비율 90%, 비아파트 주택가격 = 공시가격 × 140%",
            "감정평가액 등 다른 주택가격 산정 방법이 인정되면 실제 한도는 달라질 수 있음 — 최종 가입 가능 여부는 HUG(1566-9009) 확인",
        ],
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# 6. 특약 독소조항 검사
#    (id, 탐지식, 예외식, 심각도, 이름, 근거, 바꿔 쓸 문구)
#    예외식: 같은 문장에 있으면 '임차인을 보호하는 문장'으로 보고 탐지하지 않는다.
# ---------------------------------------------------------------------------
TOXIC_CLAUSES: list[tuple[str, str, str, str, str, str, str]] = [
    ("NO_MOVE_IN", r"전입신고.{0,20}(하지\s*않|금지|불가|유예|나중|미루|미룬|미뤄|늦추|늦춘|보류)", r"협조|즉시|당일",
     "치명", "전입신고를 막거나 미루게 하는 특약",
     "주택임대차보호법 제3조(대항력)·제10조(임차인에게 불리한 약정은 무효)",
     "임대인은 잔금 지급 당일 임차인의 전입신고와 확정일자 취득에 협조한다."),
    ("NEXT_DAY_MORTGAGE", r"(근저당|담보\s*대출|대출|저당).{0,25}(설정|실행|받).{0,25}(동의|이의.{0,8}않|허락|양해|협조|용인)|(근저당|담보\s*대출).{0,12}(추가|신규).{0,12}(가능|할\s*수)",
     r"설정하지\s*않|말소|상환|감액|전세\s*(자금)?\s*대출",
     "치명", "잔금 뒤 임대인의 추가 대출·근저당을 허용하는 특약",
     "주택임대차보호법 제3조 제1항(대항력은 전입신고 다음 날 0시부터)",
     "임대인은 잔금일 다음 날까지 근저당권 등 새 권리를 설정하지 않으며, 위반 시 임차인은 계약을 해제하고 임대인은 받은 돈 전액과 계약금 상당의 위약금을 지급한다."),
    ("NO_INSURANCE", r"(보증보험|반환보증|HUG|SGI).{0,25}(가입\s*불가|책임지지\s*않|협조.{0,6}않|관여.{0,6}않|불가.{0,6}(이의|책임))",
     r"무효|반환|해제",
     "높음", "보증보험 가입에 협조하지 않거나 책임을 피하는 특약",
     "주택임대차보호법 제10조 / HUG 전세보증금반환보증 가입 요건",
     "임대인 또는 주택의 사유로 전세보증금 반환보증 가입이 거절되면 본 계약은 무효로 하고 임대인은 계약금 전액을 즉시 반환한다."),
    ("TRUST_NO_CONSENT", r"신탁.{0,30}(동의\s*없|위탁자.{0,12}(단독|체결)|원부.{0,8}(생략|확인하지))", r"동의서를\s*교부|동의를\s*받",
     "치명", "신탁 물건인데 신탁회사 동의 없이 계약하는 특약",
     "신탁법 제4조·제31조(신탁재산의 관리·처분 권한은 수탁자에게 있음)",
     "임대인은 잔금 전까지 수탁자(신탁회사)의 임대차 동의서와 신탁원부를 교부하고, 보증금은 신탁원부에 정한 계좌로만 입금한다. 미교부 시 계약은 해제된다."),
    ("TAX_ARREARS_HIDE", r"(국세|지방세|체납|납세증명|완납증명).{0,25}(제출하지\s*않|미제출|면제|확인하지\s*않|요구하지\s*않)", r"제출한다|제시한다",
     "높음", "임대인의 세금 체납 확인을 막는 특약",
     "국세징수법 제109조·지방세징수법 제6조(임차인의 미납 세금 열람)",
     "임대인은 계약일과 잔금일에 국세·지방세 납세증명서를 제시하고, 체납이 확인되면 임차인은 계약을 해제할 수 있다."),
    ("EXCESS_RESTORE", r"(원상\s*복구|수리비|수선).{0,30}(일체|모두|전액|모든|벽지|장판|노후|도배).{0,20}임차인", r"제외|임대인이\s*부담",
     "보통", "낡아서 생긴 손상까지 임차인에게 떠넘기는 원상복구 특약",
     "민법 제623조(임대인의 수선 의무)·제654조, 주택임대차표준계약서",
     "통상적인 사용으로 생긴 마모와 노후는 원상복구 범위에서 제외한다."),
    ("DEPOSIT_FORFEIT", r"(계약금|가계약금|보증금).{0,25}(어떤\s*경우에도|어떠한\s*경우에도|무조건|일체|이유\s*불문).{0,15}(반환.{0,6}않|몰수|포기|돌려)", r"",
     "높음", "어떤 사유든 계약금을 돌려주지 않는다는 특약",
     "민법 제565조(해약금)·제398조(과다한 손해배상 예정액의 감액)",
     "임대인 사유, 선순위 권리 변동, 전세대출·보증보험 거절로 계약을 이행할 수 없으면 임대인은 계약금 전액을 즉시 반환한다."),
    ("ILLEGAL_UNIT", r"(근린\s*생활|근생|위반\s*건축물|불법\s*증축|불법\s*건축).{0,30}(감수|이의.{0,8}않|현\s*상태|현황대로|책임지지)", r"아님을\s*보증|해제",
     "치명", "위반건축물·근린생활시설의 위험을 임차인이 감수한다는 특약",
     "건축법 제79조(위반건축물에 대한 조치) / 위반건축물은 전세대출·보증보험 거절 사유",
     "임대인은 이 주택이 적법한 주거용 건축물임을 보증하며, 위반건축물로 확인되면 임차인은 계약을 해제하고 임대인은 손해를 배상한다."),
    ("DELAY_PENALTY_ONE_SIDED", r"임차인.{0,25}(지연|연체).{0,25}(위약금|연체료|연\s*\d{2,}\s*%|이율\s*\d{2,})", r"쌍방|동일",
     "보통", "임차인에게만 높은 지연이자를 물리는 특약",
     "민법 제398조(손해배상 예정액의 감액)",
     "지연손해금은 임대인과 임차인에게 같은 이율(연 5%)을 적용한다."),
    ("LANDLORD_CHANGE_SILENT", r"(매매|매도|소유권\s*이전|양도).{0,30}(임차인.{0,6}동의\s*없|통지\s*없|통보\s*없|이의.{0,8}않)", r"사전.{0,6}통지한다|해지할\s*수",
     "높음", "집을 팔 때 임차인에게 알리지 않아도 된다는 특약",
     "주택임대차보호법 제3조 제4항(양수인의 임대인 지위 승계) — 새 임대인이 무자력이면 보증금 회수가 어려워짐",
     "임대인은 주택을 매도하려면 계약 체결 전에 임차인에게 서면으로 알리고, 임차인은 통지일부터 상당한 기간 안에 계약을 해지할 수 있다."),
    ("NO_INSPECTION", r"(등기부|등기사항|건축물대장|현장\s*확인).{0,25}(생략|교부하지\s*않|확인하지\s*않|추후|나중)", r"교부한다|확인한다",
     "높음", "등기부·건축물대장 확인을 건너뛰는 특약",
     "공인중개사법 제25조(중개대상물 확인·설명 의무)",
     "계약일과 잔금일에 당일 발급한 등기사항전부증명서를 함께 확인하고 사본을 임차인에게 교부한다."),
    ("EARLY_TERMINATION_PENALTY", r"(중도\s*해지|중도\s*퇴거|만기\s*전).{0,40}(신규\s*임차인|새\s*임차인|다음\s*세입자).{0,25}(구할\s*때까지|구해야|반환하지)", r"",
     "보통", "다음 세입자를 구해야만 보증금을 돌려준다는 특약",
     "민법 제536조(동시이행) — 보증금 반환과 주택 인도는 동시에 이행해야 함",
     "계약이 끝나면 임대인은 새 임차인 유무와 관계없이 주택을 인도받는 날 보증금을 반환한다."),
    ("PRIORITY_WAIVER", r"(최우선\s*변제|우선\s*변제|대항력|확정일자).{0,25}(포기|주장하지\s*않|행사하지\s*않|후순위|양보)", r"제한하지\s*않|포기하지\s*않",
     "치명", "임차인의 대항력·우선변제권을 포기하게 하는 특약",
     "주택임대차보호법 제3조의2·제8조·제10조(강행규정 — 불리한 약정은 무효)",
     "임차인의 대항력, 우선변제권, 최우선변제권은 어떤 약정으로도 제한되지 않는다."),
    ("MANAGEMENT_FEE_UNBOUND", r"관리비.{0,30}(임의로|임대인이\s*정|정산\s*없|내역.{0,6}(비공개|공개하지)|인상할\s*수)", r"명시한다|합의",
     "보통", "관리비를 임대인 마음대로 정하거나 올릴 수 있다는 특약",
     "주택임대차표준계약서(관리비 항목과 금액 기재)",
     "월 관리비의 금액과 포함 항목을 계약서에 적고, 임대인은 임차인 동의 없이 올릴 수 없다."),
]

_SEVERITY_ORDER = {"치명": 0, "높음": 1, "보통": 2}


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.。!?])\s+|\n+|(?<=다)\.\s*|;", text)
    return [p.strip() for p in parts if p and p.strip()]


def audit_lease_clauses(contract_text: str) -> dict[str, Any]:
    """특약 문장을 하나씩 읽어 임차인에게 불리한 조항을 찾고, 근거와 바꿔 쓸 문구를 준다."""
    text = (contract_text or "").strip()
    if not text:
        return {"detected_count": 0, "critical_count": 0, "high_count": 0, "findings": [],
                "note": "특약 내용이 없습니다. 계약서 특약란의 문장을 그대로 붙여 넣어 주세요."}

    findings: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sent in _sentences(text):
        for rid, pattern, exclude, severity, title, basis, safe in TOXIC_CLAUSES:
            if rid in seen:
                continue
            if not re.search(pattern, sent):
                continue
            if exclude and re.search(exclude, sent):
                continue
            seen.add(rid)
            findings.append({
                "rule_id": rid, "severity": severity, "title": title,
                "found_in": sent[:140], "legal_basis": basis, "safe_replacement": safe,
            })
    findings.sort(key=lambda f: _SEVERITY_ORDER[f["severity"]])
    return {
        "detected_count": len(findings),
        "critical_count": sum(f["severity"] == "치명" for f in findings),
        "high_count": sum(f["severity"] == "높음" for f in findings),
        "findings": findings,
        "checked_rules": len(TOXIC_CLAUSES),
        "note": "검사하지 않는 유형의 불리한 조항이 있을 수 있습니다. 이해되지 않는 특약은 서명 전에 132에 물어보세요." if not findings else "",
    }


# ---------------------------------------------------------------------------
# 7. 계약서에 넣을 특약
# ---------------------------------------------------------------------------
def generate_safe_special_terms(risk_flags: list[str], deposit_manwon: int, move_in_date: str = "") -> dict[str, Any]:
    """위험 요인에 맞춰 계약서 특약란에 그대로 옮겨 적을 문장을 만든다."""
    d = _parse_date(move_in_date)
    day = f"{d.year}년 {d.month}월 {d.day}일(잔금일)" if d else "잔금일"
    dep = _normalize_manwon(deposit_manwon, "보증금", [])
    joined = " ".join(risk_flags or [])
    terms = [
        ("권리변동 금지", f"임대인은 {day} 다음 날까지 이 주택에 근저당권 등 새로운 권리를 설정하지 않는다. 위반하면 임차인은 계약을 해제할 수 있고, 임대인은 받은 돈 전액과 계약금 상당의 위약금을 지급한다."),
        ("보증보험 조건부", f"임대인 또는 주택의 사유로 전세보증금 반환보증(보증금 {dep:,}만 원) 가입이 거절되면 이 계약은 무효로 하고, 임대인은 계약금 전액을 즉시 반환한다."),
        ("세금 체납 확인", "임대인은 계약일과 잔금일에 국세·지방세 납세증명서를 제시한다. 체납이 확인되면 임차인은 계약을 해제할 수 있다."),
        ("전입신고 협조", "임대인은 잔금 지급 당일 임차인의 전입신고와 확정일자 취득에 협조한다."),
    ]
    if "근저당" in joined:
        terms.append(("선순위 근저당 말소", "임대인은 잔금을 받는 즉시 등기부상 근저당권을 전액 상환하고 말소 등기를 신청하며, 접수증을 임차인에게 교부한다. 이행하지 않으면 임차인은 계약을 해제할 수 있다."))
    if "신탁" in joined:
        terms.append(("신탁 물건", "임대인은 잔금 전까지 수탁자(신탁회사)의 임대차 동의서와 신탁원부를 교부한다. 보증금은 신탁원부에 정한 계좌로만 입금하며, 미교부 시 계약은 해제된다."))
    if "압류" in joined or "경매" in joined or "가처분" in joined:
        terms.append(("권리침해 말소 선행", "잔금일 전까지 압류·가압류·경매 등기가 모두 말소되지 않으면 이 계약은 해제되고, 임대인은 계약금 전액을 즉시 반환한다."))
    if "위반건축물" in joined:
        terms.append(("적법 건축물 보증", "임대인은 이 주택이 적법한 주거용 건축물임을 보증하며, 위반건축물로 확인되면 임차인은 계약을 해제할 수 있다."))
    if "다가구" in joined or "선순위_임차" in joined:
        terms.append(("선순위 임차보증금 고지", "임대인은 이 건물의 다른 임차인 보증금 합계가 계약 시 고지한 금액과 같음을 보증하고, 확정일자 부여현황을 교부한다. 사실과 다르면 임차인은 계약을 해제할 수 있다."))
    clauses = [f"{i}. [{name}] {body}" for i, (name, body) in enumerate(terms, 1)]
    return {"clause_count": len(clauses), "copy_ready_clauses": clauses,
            "how_to_use": "계약서 '특약사항'란에 그대로 적고, 임대인·임차인·중개사가 함께 확인한 뒤 서명하세요."}


# ---------------------------------------------------------------------------
# 8. 최우선변제·경매 배당 계산
# ---------------------------------------------------------------------------
def calculate_priority_repayment(
    region: str,
    deposit_manwon: int,
    auction_price_manwon: int = 0,
    prior_mortgage_manwon: int = 0,
    first_lien_date: str = "",
) -> dict[str, Any]:
    """집이 경매로 넘어갔을 때 얼마를 돌려받는지 계산한다. 기준표는 '가장 먼저 설정된 근저당 날짜'로 고른다."""
    notes: list[str] = []
    deposit = _normalize_manwon(deposit_manwon, "보증금", notes)
    auction = _normalize_manwon(auction_price_manwon, "예상 낙찰가", notes)
    mortgage = max(_normalize_manwon(prior_mortgage_manwon, "선순위 근저당", notes), 0)
    zone = classify_region(region)

    lien = _parse_date(first_lien_date)
    era_start, table = PRIORITY_ERAS[0]
    era_known = True
    if lien:
        if lien < OLDEST_ERA_START:
            era_known = False
        else:
            for start, tbl in PRIORITY_ERAS:
                if lien >= start:
                    era_start, table = start, tbl
                    break
    limit, top = table[zone]
    cur_limit, cur_top = PRIORITY_ERAS[0][1][zone]

    if not era_known:
        return {
            "is_small_tenant_eligible": None,
            "region_zone": REGION_LABELS[zone],
            "first_lien_date": lien.isoformat() if lien else "",
            "message": f"가장 먼저 설정된 근저당이 {lien.isoformat()}로, 이 도구가 가진 기준표({OLDEST_ERA_START.isoformat()} 이후) 범위 밖입니다. 당시 기준은 지금보다 훨씬 낮으므로 최우선변제를 기대하지 말고, 국가법령정보센터에서 주택임대차보호법 시행령 부칙을 확인하세요.",
            "disclaimer": DISCLAIMER,
        }

    eligible = 0 < deposit <= limit
    protected = min(deposit, top) if eligible else 0
    sim_auction = auction if auction > 0 else 0
    result: dict[str, Any] = {
        "region_zone": REGION_LABELS[zone],
        "applied_table": f"{era_start.isoformat()} 시행 기준 (보증금 {limit:,}만 원 이하 → 최대 {top:,}만 원)",
        "applied_because": (f"가장 먼저 설정된 근저당이 {lien.isoformat()}이므로 그날 시행 중이던 기준을 적용" if lien
                            else "근저당 설정일이 없어 현행 기준을 적용 — 근저당이 있는 집이면 설정일을 꼭 알려 주세요"),
        "is_small_tenant_eligible": eligible,
        "priority_repayment_max_manwon": protected,
        "input_notes": notes,
    }
    if lien and (limit, top) != (cur_limit, cur_top):
        would_now = 0 < deposit <= cur_limit
        if would_now and not eligible:
            result["trap_warning"] = (
                f"현행 기준(보증금 {cur_limit:,}만 원 이하)으로는 소액임차인처럼 보이지만, 이 집은 근저당이 {lien.isoformat()}에 설정돼 "
                f"당시 기준({limit:,}만 원 이하)이 적용됩니다. 보증금 {deposit:,}만 원은 최우선변제 대상이 아닙니다."
            )
        elif eligible:
            result["trap_warning"] = (
                f"근저당 설정일({lien.isoformat()}) 기준이 적용돼 최우선변제 한도가 현행 {cur_top:,}만 원이 아니라 {top:,}만 원입니다."
            )

    if sim_auction > 0:
        half_cap = sim_auction // 2
        actual_top = min(protected, half_cap)
        after_top = sim_auction - actual_top
        to_mortgage = min(mortgage, after_top)
        after_mortgage = after_top - to_mortgage
        rest = min(deposit - actual_top, after_mortgage)
        recovered = actual_top + rest
        result["auction_simulation"] = {
            "assumed_auction_price_manwon": sim_auction,
            "order": [
                f"① 최우선변제(낙찰가의 1/2 한도): {actual_top:,}만 원",
                f"② 선순위 근저당: {to_mortgage:,}만 원",
                f"③ 내 나머지 보증금(확정일자 순위): {rest:,}만 원",
            ],
            "estimated_recovery_manwon": recovered,
            "estimated_loss_manwon": max(0, deposit - recovered),
            "assumption": "경매 비용, 당해세·체납 세금, 다른 임차인은 반영하지 않았습니다. 실제 회수액은 이보다 적을 수 있습니다.",
        }
    result["basis"] = ["주택임대차보호법 제8조, 같은 법 시행령 제10조·제11조 및 개정 부칙(기존 담보물권자에게는 종전 규정 적용)"]
    result["disclaimer"] = DISCLAIMER
    return result


# ---------------------------------------------------------------------------
# 9. 계약 일정표
# ---------------------------------------------------------------------------
def build_contract_timeline(
    contract_date: str,
    balance_date: str,
    lease_months: int = 24,
    deposit_manwon: int = 0,
    monthly_rent_manwon: int = 0,
) -> dict[str, Any]:
    """계약일과 잔금일을 받아, 날짜별로 무엇을 해야 하는지와 놓치면 안 되는 기한을 만든다."""
    c = _parse_date(contract_date)
    b = _parse_date(balance_date)
    if not c or not b:
        return {"error": "계약일과 잔금일을 날짜로 알려 주세요. (예: 2026-12-20, 2027-01-15)"}
    if b < c:
        return {"error": "잔금일이 계약일보다 빠릅니다. 날짜를 다시 확인해 주세요."}
    months = lease_months if 1 <= lease_months <= 120 else 24
    deposit = _normalize_manwon(deposit_manwon, "보증금", [])
    end = _add_months(b, months)
    report_due = c + timedelta(days=30)
    must_report = deposit > 6000 or monthly_rent_manwon > 30
    hug_due = _add_months(b, months // 2)
    renew_from, renew_to = _add_months(end, -6), _add_months(end, -2)

    steps = [
        {"when": "계약 전", "do": "등기부·건축물대장 확인, 임대인 납세증명서 요청, (다가구면) 확정일자 부여현황 요청",
         "why": "등기부에 안 나오는 위험(세금 체납, 먼저 들어온 세입자, 위반건축물)을 걸러냅니다."},
        {"when": _fmt(c), "label": "계약일", "do": "계약 직전에 등기부를 새로 떼어 보고, 소유자와 신분증·계좌 명의가 같은지 확인. 특약을 넣고 서명. 이 등기부 내용은 보관해 두세요.",
         "why": "잔금일에 다시 뗀 등기부와 비교할 기준이 됩니다."},
        {"when": _fmt(report_due), "label": "임대차 신고 기한",
         "do": ("주민센터나 부동산거래관리시스템에서 주택 임대차 계약 신고. 신고하면 확정일자가 함께 부여됩니다." if must_report
                else "신고 의무 대상은 아니지만(보증금 6,000만 원 이하·월세 30만 원 이하) 확정일자는 꼭 받으세요."),
         "why": "계약일부터 30일 이내 신고 의무(부동산 거래신고 등에 관한 법률 제6조의2). 수도권·광역시·세종·제주와 도의 시 지역에 적용됩니다."},
        {"when": _fmt(b - timedelta(days=1)), "label": "잔금 전날", "do": "이체 한도 확인, 임대인 본인 명의 계좌 재확인, 전입신고 준비(정부24).",
         "why": "잔금일에 허둥대다 확인 절차를 건너뛰는 일을 막습니다."},
        {"when": _fmt(b), "label": "잔금일 — 송금 전", "do": "등기부를 다시 떼어 계약일 등기부와 비교(집지킴이에 두 장을 주면 달라진 점을 찾아 줍니다). 변동이 있으면 송금 중단.",
         "why": "계약일과 잔금일 사이에 근저당·압류가 새로 생기는 것이 대표적인 사기 수법입니다."},
        {"when": _fmt(b), "label": "잔금일 — 송금 후", "do": "열쇠를 받고 같은 날 전입신고 + 확정일자.",
         "why": "대항력은 '이사 + 전입신고'를 마친 다음 날 0시에 생깁니다. 하루 늦으면 하루 더 무방비입니다."},
        {"when": _fmt(b + timedelta(days=1)), "label": "다음 날 0시 — 대항력 발생", "do": "등기부를 한 번 더 떼어, 잔금일 당일에 접수된 근저당이 없는지 확인.",
         "why": "잔금일 당일 접수된 근저당은 내 보증금보다 앞섭니다. 특약(권리변동 금지)으로 해제를 요구할 수 있는 근거가 됩니다."},
        {"when": _fmt(hug_due), "label": "보증보험 신청 마감", "do": "전세보증금 반환보증 신청(HUG·HF·SGI). 입주 직후에 하는 것이 가장 좋습니다.",
         "why": f"HUG는 계약기간의 절반({months // 2}개월)이 지나기 전까지만 받습니다."},
        {"when": f"{_fmt(renew_from)} ~ {_fmt(renew_to)}", "label": "갱신·이사 통지 기간", "do": "나갈 계획이면 이 기간 안에 문자 등 기록이 남는 방법으로 임대인에게 통지.",
         "why": "만기 6개월 전부터 2개월 전까지 통지하지 않으면 같은 조건으로 자동 연장됩니다(주택임대차보호법 제6조)."},
        {"when": _fmt(end), "label": "계약 만기", "do": "보증금을 받기 전에는 짐을 빼거나 전입을 옮기지 마세요. 못 받으면 임차권등기명령을 신청한 뒤 이사.",
         "why": "점유와 전입을 잃으면 대항력도 잃습니다(주택임대차보호법 제3조의3)."},
    ]
    notes = []
    if b.weekday() >= 5:
        notes.append(f"잔금일이 {_WEEKDAYS[b.weekday()]}요일입니다. 주말·공휴일에 한 전입신고는 다음 영업일에 처리돼 대항력이 그만큼 늦게 생깁니다. 평일 오전으로 잡는 편이 안전합니다.")
    steps = [steps[0]] + sorted(steps[1:], key=lambda s: s["when"][:10])
    return {"contract_date": _fmt(c), "balance_date": _fmt(b), "lease_end_date": _fmt(end), "steps": steps, "cautions": notes, "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------------------
# 10. 협상 문안과 행동 계획
# ---------------------------------------------------------------------------
SUPPORT_CONTACTS = {
    "대한법률구조공단 무료 법률상담": "132",
    "전세피해지원센터": "1533-8119",
    "주택도시보증공사(HUG) 콜센터": "1566-9009",
    "국토교통부 민원 콜센터(불법 중개 신고)": "1599-0001",
}


def generate_negotiation_and_action_plan(risk_grade: str, key_issues: list[str], deposit_manwon: int, counterpart_type: str = "공인중개사") -> dict[str, Any]:
    """위험 등급에 맞춰 상대에게 보낼 메시지 초안과 다음 행동을 만든다."""
    dep = _normalize_manwon(deposit_manwon, "보증금", [])
    issues = [i.replace("_", " ") for i in (key_issues or [])][:4]
    issue_txt = ", ".join(issues) if issues else "권리관계와 보증보험 가입 가능 여부"
    who = counterpart_type or "공인중개사"
    if risk_grade == "계약금지":
        msg = (f"{who}님, 안녕하세요. 알려 주신 매물을 확인해 보니 {issue_txt} 문제가 있어 보증금 {dep:,}만 원을 지키기 어렵다고 판단했습니다. "
               "계약은 진행하지 않겠습니다. 이미 보낸 가계약금이 있다면 반환 부탁드립니다.")
        steps = ["서명과 추가 송금을 멈춥니다.", "등기부, 계약서 초안, 중개사와 나눈 메시지를 모두 캡처해 둡니다.",
                 "가계약금 반환을 거부하면 132에 상담한 뒤 내용증명을 보냅니다."]
    elif risk_grade == "위험":
        msg = (f"{who}님, 안녕하세요. 보증금 {dep:,}만 원 기준으로 확인해 보니 {issue_txt} 부분이 걱정됩니다. "
               "① 보증금을 보증보험 한도 안으로 낮추거나 일부를 월세로 돌리는 것, ② 잔금과 동시에 근저당을 말소하는 특약, "
               "③ 보증보험이 거절되면 계약금을 전액 돌려받는 특약, 이 세 가지를 임대인께 확인해 주실 수 있을까요?")
        steps = ["세 가지 조건 중 받아들여지는 것을 계약서 특약으로 적습니다.", "계약일에 임대인 납세증명서를 확인합니다.",
                 "HUG 안심전세 앱에서 보증보험 가입 가능 여부를 미리 조회합니다.", "조건이 하나도 받아들여지지 않으면 계약하지 않습니다."]
    else:
        msg = (f"{who}님, 안녕하세요. 보증금 {dep:,}만 원 계약 건으로 연락드립니다. 계약서 특약란에 "
               "① 잔금일 다음 날까지 권리변동 금지, ② 보증보험 거절 시 계약 무효와 계약금 반환, ③ 납세증명서 제시, 세 가지를 넣고 진행하고 싶습니다.")
        steps = ["계약일과 잔금일 오전에 등기부를 각각 새로 떼어 봅니다.", "잔금일 당일 전입신고와 확정일자를 마칩니다.", "입주 직후 전세보증금 반환보증에 가입합니다."]
    return {"risk_grade": risk_grade, "message_draft": msg, "action_steps": steps, "support_contacts": SUPPORT_CONTACTS}


# ---------------------------------------------------------------------------
# 11. 종합 진단
# ---------------------------------------------------------------------------
def full_jeonse_diagnosis(
    raw_registry_text: str = "",
    contract_text: str = "",
    deposit_manwon: int = 0,
    market_price_manwon: int = 0,
    public_price_manwon: int = 0,
    prior_mortgage_manwon: int = -1,
    region: str = "",
    housing_type: str = "빌라/다세대",
    is_illegal_building: bool = False,
    prior_tenant_deposits_manwon: int = 0,
) -> dict[str, Any]:
    """등기부·특약·금액을 한 번에 받아 등급, 이유, 보증보험 한도, 넣을 특약, 보낼 메시지까지 낸다."""
    has_registry = bool((raw_registry_text or "").strip())
    reg = parse_registry_text(raw_registry_text) if has_registry else {}
    mortgage = prior_mortgage_manwon if prior_mortgage_manwon >= 0 else reg.get("total_prior_mortgage_manwon", 0) + reg.get("total_prior_jeonse_right_manwon", 0)
    is_trust = bool(reg.get("is_trust"))
    has_seizure = bool(reg.get("seizure_or_auction")) or bool(reg.get("tenant_registration_orders"))
    region_used = region or reg.get("address", "") or ""

    missing: list[str] = []
    if not has_registry:
        missing.append("등기부 내용 — 인터넷등기소(iros.go.kr)에서 700원에 열람한 내용을 붙여 넣어 주세요.")
    if deposit_manwon <= 0:
        missing.append("보증금")
    if market_price_manwon <= 0:
        missing.append("매매 시세 — 실거래가 공개시스템(rt.molit.go.kr)의 같은 건물 최근 거래가")
    if public_price_manwon <= 0 and "아파트" not in housing_type:
        missing.append("공시가격 — 부동산공시가격알리미(realtyprice.kr). 없으면 보증보험 한도를 계산하지 못합니다.")
    if not (contract_text or "").strip():
        missing.append("특약 문구 — 계약서 초안의 특약사항")

    safety = (evaluate_jeonse_safety(deposit_manwon, market_price_manwon, public_price_manwon, mortgage, is_trust,
                                     has_seizure, is_illegal_building, housing_type, prior_tenant_deposits_manwon)
              if deposit_manwon > 0 and market_price_manwon > 0 else {})
    clauses = audit_lease_clauses(contract_text)

    grades = ["안전", "주의", "위험", "계약금지"]
    grade = safety.get("risk_grade", "")
    if not grade:
        grade = "계약금지" if has_seizure else ("위험" if is_trust else "판정 보류")
    crit = clauses.get("critical_count", 0)
    if grade in grades:
        if crit >= 2:
            grade = "계약금지"
        elif crit == 1 and grades.index(grade) < 2:
            grade = "위험"
        elif clauses.get("high_count", 0) and grade == "안전":
            grade = "주의"

    flags = list(reg.get("risk_flags", [])) + [f["title"] for f in clauses.get("findings", [])]
    if is_illegal_building:
        flags.append("위반건축물")
    if safety.get("hug", {}).get("excess_manwon"):
        flags.append(f"보증보험_한도_{safety['hug']['excess_manwon']:,}만원_초과")
    if prior_tenant_deposits_manwon > 0 or "다가구" in housing_type:
        flags.append("다가구_선순위_임차보증금_확인")

    reasons = [d["reason"] for d in safety.get("score_breakdown", []) if d.get("points", 0) < 0][:3]
    reasons += [f"특약: {f['title']}" for f in clauses.get("findings", []) if f["severity"] == "치명"][:2]

    headline = {
        "계약금지": "이 조건으로는 계약하지 마세요.",
        "위험": "조건을 바꾸지 않으면 계약하지 않는 편이 안전합니다.",
        "주의": "계약할 수 있지만 특약을 넣고 확인 절차를 지켜야 합니다.",
        "안전": "입력하신 자료에서는 큰 위험이 보이지 않습니다. 잔금일 확인 절차만 지키세요.",
        "판정 보류": "자료가 부족해 등급을 매기지 못했습니다. 아래 빠진 자료를 알려 주세요.",
    }[grade]

    report: dict[str, Any] = {
        "summary_risk_grade": grade,
        "headline": headline,
        "top_reasons": reasons,
        "missing_inputs": missing,
        "registry_analysis": reg,
        "jeonse_safety": safety,
        "toxic_clause_audit": clauses,
    }
    if deposit_manwon > 0:
        report["priority_repayment"] = calculate_priority_repayment(
            region_used, deposit_manwon, int(round(market_price_manwon * 0.7)) if market_price_manwon > 0 else 0,
            mortgage, reg.get("first_lien_date", ""))
        report["recommended_special_terms"] = generate_safe_special_terms(flags, deposit_manwon)
        if grade != "판정 보류":
            report["negotiation_and_action"] = generate_negotiation_and_action_plan(grade, flags or reasons, deposit_manwon)
    report["still_unverified"] = reg.get("not_visible_in_registry") or [
        "임대인의 국세·지방세 체납", "다가구주택의 선순위 임차보증금", "위반건축물 여부"]
    report["engine_version"] = ENGINE_VERSION
    report["disclaimer"] = DISCLAIMER
    return report


# ---------------------------------------------------------------------------
# 12. 연습용 사례 (모두 지어낸 주소·이름)
# ---------------------------------------------------------------------------
_REG_A = """[표제부] 소재지번: 서울특별시 강서구 가나동 123-4 가나빌라 202호
[갑구]
1 소유권보존 2019년3월4일 제10231호 소유자 김가나
2 소유권이전 2024년6월12일 제48213호 2024년5월20일 매매 소유자 이다라 거래가액 금235,000,000원
[을구]
1 근저당권설정 2024년6월12일 제48214호 채권최고액 금36,000,000원 채무자 이다라 근저당권자 주식회사마바은행"""

_REG_B = """[표제부] 소재지번: 인천광역시 미추홀구 사아동 55-1 사아타운 301호
[갑구]
1 소유권보존 2020년8월3일 제7001호 소유자 박자차
2 소유권이전 2025년2월10일 제9102호 2025년2월10일 신탁 수탁자 주식회사카타신탁
3 신탁 2025년2월10일 제9102호 신탁원부 제2025-118호
4 임의경매개시결정 2026년10월2일 제55120호 채권자 주식회사파하저축은행
[을구]
1 근저당권설정 2025년2월10일 제9103호 채권최고액 금120,000,000원 채무자 박자차 근저당권자 주식회사파하저축은행"""

_REG_C = """[표제부] 소재지번: 서울특별시 관악구 거너동 88-9 거너하우스 3층 302호
[갑구]
1 소유권보존 2012년5월21일 제3301호 소유자 최더러
[을구]
1 근저당권설정 2012년5월21일 제3302호 채권최고액 금60,000,000원 채무자 최더러 근저당권자 머버신용협동조합
2 1번근저당권설정등기말소 2020년9월14일 제40122호 2020년9월14일 해지"""

_REG_D_BEFORE = """[표제부] 소재지번: 경기도 부천시 서어동 11-2 서어빌 401호
[갑구]
1 소유권보존 2018년4월9일 제2210호 소유자 정저처
[을구]
기록사항 없음"""

_REG_D_AFTER = """[표제부] 소재지번: 경기도 부천시 서어동 11-2 서어빌 401호
[갑구]
1 소유권보존 2018년4월9일 제2210호 소유자 정저처
[을구]
1 근저당권설정 2027년1월15일 제1893호 채권최고액 금156,000,000원 채무자 정저처 근저당권자 주식회사커터캐피탈"""

_REG_E = """[표제부] 소재지번: 서울특별시 은평구 퍼허동 7-3 퍼허빌라 101호
[갑구]
1 소유권보존 2017년11월6일 제8100호 소유자 한고노
[을구]
1 근저당권설정 2019년10월8일 제61002호 채권최고액 금72,000,000원 채무자 한고노 근저당권자 주식회사도로은행"""

SAMPLE_CASES: dict[str, dict[str, Any]] = {
    "A": {
        "title": "서울 빌라 전세 2억 3천 — 겉보기엔 평범한 계약",
        "story": "시세 2억 4천짜리 빌라에 전세 2억 3천. 중개사는 '요즘 다 이렇게 한다'고 합니다.",
        "inputs": {"raw_registry_text": _REG_A,
                   "contract_text": "1. 전입신고는 임대인 요청 시 일주일 유예한다.\n2. 임대인이 잔금일에 추가 대출을 받아 근저당을 설정하는 것에 임차인은 동의한다.\n3. 보증보험 가입 불가 시 임대인은 책임지지 않는다.",
                   "deposit_manwon": 23000, "market_price_manwon": 24000, "public_price_manwon": 16000,
                   "region": "서울", "housing_type": "빌라/다세대"},
        "tool": "full_jeonse_diagnosis", "expected": "계약금지",
    },
    "B": {
        "title": "인천 신탁 물건 — '집주인'이 집주인이 아닌 경우",
        "story": "등기부 소유자는 신탁회사인데, 계약은 원래 주인과 하자고 합니다.",
        "inputs": {"raw_registry_text": _REG_B,
                   "contract_text": "신탁 물건이나 위탁자가 단독으로 체결하며 신탁원부 확인은 생략한다.",
                   "deposit_manwon": 14000, "market_price_manwon": 21000, "public_price_manwon": 15000,
                   "region": "인천", "housing_type": "빌라/다세대"},
        "tool": "full_jeonse_diagnosis", "expected": "계약금지",
    },
    "C": {
        "title": "서울 원룸 월세 보증금 5천 — 괜찮은 계약의 예",
        "story": "말소된 옛 근저당이 등기부에 남아 있어 불안합니다. 실제로는 지워진 권리입니다.",
        "inputs": {"raw_registry_text": _REG_C,
                   "contract_text": "1. 통상적인 사용에 따른 마모는 임대인이 부담한다.\n2. 임대인은 잔금일 다음 날까지 근저당을 설정하지 않는다.\n3. 임대인은 잔금 당일 전입신고에 협조한다.",
                   "deposit_manwon": 5000, "market_price_manwon": 22000, "public_price_manwon": 16000,
                   "region": "서울", "housing_type": "원룸/다가구"},
        "tool": "full_jeonse_diagnosis", "expected": "안전",
    },
    "D": {
        "title": "잔금일 아침 — 계약일엔 깨끗했던 등기부",
        "story": "계약일에는 근저당이 없었습니다. 잔금 보내기 직전에 등기부를 다시 뗐습니다.",
        "inputs": {"before_text": _REG_D_BEFORE, "after_text": _REG_D_AFTER},
        "tool": "compare_registry_snapshots", "expected": "잔금 보류",
    },
    "E": {
        "title": "서울 보증금 1억 4천 — '소액임차인이라 5,500만 원은 보장된다'는 말",
        "story": "중개사가 '소액임차인이라 최우선변제 5,500만 원은 무조건 받는다'고 합니다. 그런데 근저당이 2019년에 설정됐습니다.",
        "inputs": {"region": "서울", "deposit_manwon": 14000, "auction_price_manwon": 15000,
                   "prior_mortgage_manwon": 7200, "first_lien_date": "2019-10-08"},
        "tool": "calculate_priority_repayment", "expected": "소액임차인 아님",
        "registry_text_for_reference": _REG_E,
    },
}


def list_sample_cases() -> dict[str, Any]:
    """등기부가 없어도 바로 써 볼 수 있는 연습용 사례 목록."""
    return {
        "cases": [{"case_id": k, "title": v["title"], "story": v["story"], "uses_tool": v["tool"]} for k, v in SAMPLE_CASES.items()],
        "how_to_use": "예: '연습 사례 A로 진단해 줘'. get_sample_case로 입력값을 받아 해당 도구에 그대로 넣으면 됩니다.",
        "note": "모든 주소와 이름은 지어낸 것입니다.",
    }


def get_sample_case(case_id: str) -> dict[str, Any]:
    """연습용 사례 하나의 입력값을 돌려준다."""
    key = (case_id or "").strip().upper()[:1]
    if key not in SAMPLE_CASES:
        return {"error": f"'{case_id}' 사례는 없습니다.", "available": list(SAMPLE_CASES)}
    c = SAMPLE_CASES[key]
    return {"case_id": key, "title": c["title"], "story": c["story"], "run_tool": c["tool"], "inputs": c["inputs"]}
