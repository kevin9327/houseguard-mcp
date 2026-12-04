"""Deterministic Korean Jeonse/Wolse lease risk audit & contract defense engine."""
from __future__ import annotations

import re
from typing import Any

# 2026 주택임대차보호법 시행령 소액임차인 최우선변제 기준 (단위: 만원)
PRIORITY_REGIONS: dict[str, tuple[int, int, str]] = {
    "서울": (16500, 5500, "서울특별시 (보증금 1억 6,500만 원 이하 → 최대 5,500만 원)"),
    "과밀억제": (14500, 4800, "수도권 과밀억제권역·세종·용인·화성·김포 (1억 4,500만 원 이하 → 최대 4,800만 원)"),
    "세종": (14500, 4800, "세종특별자치시 (과밀억제권역 준용: 1억 4,500만 원 이하 → 최대 4,800만 원)"),
    "용인": (14500, 4800, "용인시 (1억 4,500만 원 이하 → 최대 4,800만 원)"),
    "화성": (14500, 4800, "화성시 (1억 4,500만 원 이하 → 최대 4,800만 원)"),
    "김포": (14500, 4800, "김포시 (1억 4,500만 원 이하 → 최대 4,800만 원)"),
    "인천": (14500, 4800, "인천광역시(과밀억제권역: 1억 4,500만 원 이하 → 최대 4,800만 원)"),
    "광역시": (8500, 2800, "광역시·안산·광주·파주·이천·평택 (8,500만 원 이하 → 최대 2,800만 원)"),
    "부산": (8500, 2800, "부산광역시 (8,500만 원 이하 → 최대 2,800만 원)"),
    "대구": (8500, 2800, "대구광역시 (8,500만 원 이하 → 최대 2,800만 원)"),
    "대전": (8500, 2800, "대전광역시 (8,500만 원 이하 → 최대 2,800만 원)"),
    "광주": (8500, 2800, "광주광역시/경기도 광주시 (8,500만 원 이하 → 최대 2,800만 원)"),
    "울산": (8500, 2800, "울산광역시 (8,500만 원 이하 → 최대 2,800만 원)"),
    "기타": (7500, 2500, "그 밖의 지역 (7,500만 원 이하 → 최대 2,500만 원)"),
}

# 14대 독소조항 탐지 규칙 (pattern_id, regex, severity, title, law_ref, safe_replacement)
TOXIC_CLAUSES: list[tuple[str, str, str, str, str, str]] = [
    ("NO_MOVE_IN", r"전입신고.{0,12}(하지\s*않|금지|불가|유예|나중|미루)", "치명",
     "전입신고 금지·지연 특약", "주택임대차보호법 제3조·제10조 (임차인 불리 약정 무효)",
     "임대인은 잔금 지급 당일 임차인의 전입신고 및 확정일자 취득에 즉시 협조한다."),
    ("NEXT_DAY_MORTGAGE", r"(근저당|담보|대출).{0,15}(설정|동의|협조|허락|이의)", "치명",
     "임대인 추가 근저당 설정 허용·묵인 조항", "주택임대차보호법 제3조 제1항 (대항력 익일 0시 효력)",
     "잔금일 다음 날까지 등기부상 권리변동이 발생하지 않으며, 위반 시 계약을 즉시 해제하고 위약금 배액 배상한다."),
    ("NO_INSURANCE", r"(보증보험|HUG|SGI).{0,15}(가입\s*불가|책임지지|협조.{0,6}않|본인\s*부담|미가입.{0,6}(동의|조건|약정))", "높음",
     "전세보증보험 가입 비협조·면책 조항", "민간임대주택 특별법 제49조 / HUG 보증규정",
     "HUG 전세보증보험 가입 불가(물건·임대인 사유 포함) 시 본 계약은 무효로 하고 계약금·중도금 전액을 즉시 반환한다."),
    ("TRUST_NO_CONSENT", r"신탁.{0,15}(수탁자\s*동의\s*없|위탁자.{0,10}체결|신탁원부.{0,6}생략)", "치명",
     "신탁부동산 수탁자 서면동의 누락", "신탁법 제2조·대법원 판례 (수탁자 동의 없는 임대차 무효/불법점유)",
     "수탁자(신탁회사)의 사전 서면 동의서 및 신탁원부를 잔금 전 교부하며 미제출 시 계약을 해제한다."),
    ("TAX_ARREARS_HIDE", r"(국세|지방세|체납|완납증명).{0,15}(미제출|면제|제출하지|별도\s*확인\s*않)", "높음",
     "국세·지방세 납세증명서 제출 회피 조항", "국세징수법 제109조 (임차인 미납국세 열람권)",
     "임대인은 계약 시 국세·지방세 완납증명서를 제출하고, 잔금 전 미납 조세 발생 시 전액 변제한다."),
    ("EXCESS_RESTORE", r"(원상복구|수리비).{0,20}(일체|모두|전액|벽지|장판|노후).{0,15}임차인", "보통",
     "통상 마모까지 임차인에게 전가하는 과도한 원상복구 조항", "민법 제623조·임대차표준계약서",
     "통상적인 사용으로 인한 자연 마모·노후화는 임차인의 원상복구 의무에서 제외한다."),
    ("DEPOSIT_FORFEIT", r"(계약금|보증금).{0,15}(어떤\s*경우에도|무조건|일체).{0,10}(반환.{0,4}않|몰수|포기)", "높음",
     "귀책사유 불문 계약금 몰수 조항", "민법 제565조·약관규제법",
     "임대인 귀책 또는 선순위 권리 변동·대출 부결·보증보험 거절 시 계약금 전액을 즉시 반환한다."),
    ("ILLEGAL_UNIT", r"(근린생활|근생|위반건축물|불법증축).{0,15}(감수|이의.{0,5}제기.{0,4}않|현황대로)", "치명",
     "위반건축물·근린생활시설 위험 감수 강요 조항", "건축법 제79조 / HUG 보증 거절 사유",
     "임대인은 목적물이 합법적 주거용 건축물임을 보증하며 위반건축물 판명 시 계약을 즉시 해지한다."),
    ("DELAY_PENALTY_ONE_SIDED", r"임차인.{0,15}지연.{0,15}(위약금|연체료|이율\s*\d{2,}%)", "보통",
     "일방적 고율 지연이자 부과 조항", "민법 제398조 (손해배상 예정액 감액)",
     "계약 불이행 시 지체상금률은 법정이율(연 5%) 범위 내에서 쌍방 동일하게 적용한다."),
    ("LANDLORD_CHANGE_SILENT", r"(매매|소유권\s*이전|양도).{0,15}(임차인\s*동의\s*없|통지\s*없이|승계\s*거부)", "높음",
     "임대인 변경(갭투자 매도) 무통지 조항", "주택임대차보호법 제3조 제4항",
     "임대인이 목적물을 제3자에게 매도할 경우 계약 체결 전 임차인에게 사전 서면 통지한다."),
    ("NO_INSPECTION", r"(현장\s*확인|등기부|건축물대장).{0,15}(생략|제출.{0,4}않|추후)", "높음",
     "권리서류 확인 생략·추후 교부 특약", "공인중개사법 제25조 (중개대상물 확인·설명 의무)",
     "계약·중도금·잔금 각 단계마다 당일 발급 등기사항전부증명서 및 건축물대장을 교부 확인한다."),
    ("EARLY_TERMINATION_PENALTY", r"(중도해지|퇴거).{0,15}(신규\s*임차인|중개보수\s*쌍방|보증금\s*미반환)", "보통",
     "일방적 중도해지 패널티 전가 조항", "민법 제635조·공인중개사법 시행규칙",
     "계약기간 만료 또는 임대인 사유 해지 시 중개보수는 임대인이 부담하며 퇴거일 즉시 보증금을 반환한다."),
    ("PRIORITY_WAIVER", r"(최우선변제|대항력|확정일자).{0,15}(포기|유보|양보|후순위\s*감수)", "치명",
     "임차인 법정 우선변제권 포기 요구 조항", "주택임대차보호법 제8조·제10조 (강행규정 위반 무효)",
     "임차인의 대항력·확정일자·최우선변제권은 어떠한 약정으로도 제한하거나 후순위로 밀리지 않는다."),
    ("MANAGEMENT_FEE_UNBOUND", r"(관리비).{0,15}(임대인\s*임의|정산\s*없|상세\s*내역\s*비공개)", "보통",
     "정액 관리비 내역 비공개·임의 인상 조항", "주택임대차표준계약서 제3조 (관리비 항목 명시)",
     "월 관리비는 세부 비목과 산정 기준을 계약서에 명시하며 임대인이 임의로 증액할 수 없다."),
]


def _parse_krw_amount(raw: str) -> int:
    """Parse Korean currency strings like '1억 8,000만원', '240,000,000원', '5500만원' into manwon."""
    s = raw.replace(",", "").replace(" ", "")
    total = 0
    m_eok = re.search(r"(\d+(?:\.\d+)?)억", s)
    if m_eok:
        total += int(round(float(m_eok.group(1)) * 10000))
        s = s[m_eok.end():]
    m_man = re.search(r"(\d+(?:\.\d+)?)만", s)
    if m_man:
        total += int(round(float(m_man.group(1))))
    elif total > 0:
        m_rem = re.search(r"^(\d+)", s)
        if m_rem:
            val = int(m_rem.group(1))
            total += val // 10000 if val >= 10000 else val
    else:
        m_won = re.search(r"(\d+)원?", s)
        if m_won:
            val = int(m_won.group(1))
            total = val // 10000 if val >= 10000 else val
    return total


def parse_registry_text(raw_text: str) -> dict[str, Any]:
    """등기부등본(표제부·갑구·을구) 텍스트에서 주소, 소유자, 신탁·압류·근저당 등 위험 권리를 추출합니다."""
    text = (raw_text or "").strip()
    if not text:
        return {"error": "입력된 등기부등본 텍스트가 비어 있습니다.", "risk_flags": []}

    addr_m = re.search(r"(?:소재지번|소재지|주소|부동산의\s*표시)[:\s]*([^\n]+)", text)
    address = addr_m.group(1).strip() if addr_m else "미확인 (표제부 주소 미표기)"

    owner_m = re.search(r"소유자[:\s]*([^\n(,]+)", text)
    owner_name = owner_m.group(1).strip() if owner_m else "미확인"
    is_corp_owner = bool(re.search(r"주식회사|\(주\)|법인|유한회사|유동화|투자회사|신탁", owner_name))

    has_trust = bool(re.search(r"신탁|수탁자|신탁원부", text))
    seizure_hits = sorted(set(re.findall(r"(압류|가압류|강제경매개시결정|임의경매개시결정|경매개시결정|가처분|임차권등기명령)", text)))

    mortgages: list[dict[str, Any]] = []
    for line in text.splitlines():
        if re.search(r"근저당권|채권최고액", line) and "말소" not in line and "해지" not in line:
            amt_m = re.search(r"금?\s*([\d,]+(?:\s*억)?(?:\s*[\d,]+만)?\s*원)", line)
            if amt_m:
                mortgages.append({"raw": line.strip(), "amount_manwon": _parse_krw_amount(amt_m.group(1))})

    total_prior_mortgage = sum(m["amount_manwon"] for m in mortgages)
    has_jeonse_right = bool(re.search(r"전세권설정", text) and not re.search(r"전세권말소", text))

    flags: list[str] = []
    if has_trust:
        flags.append("신탁등기_존재")
    if seizure_hits:
        flags.append(f"권리침해({','.join(seizure_hits)})")
    if total_prior_mortgage > 0:
        flags.append(f"선순위_근저당_{total_prior_mortgage:,}만원")
    if is_corp_owner:
        flags.append("법인_임대인")
    if has_jeonse_right:
        flags.append("선순위_전세권")

    return {
        "address": address,
        "owner": owner_name,
        "is_corporate_owner": is_corp_owner,
        "is_trust": has_trust,
        "seizure_or_auction_flags": seizure_hits,
        "active_mortgages": mortgages,
        "total_prior_mortgage_manwon": total_prior_mortgage,
        "has_prior_jeonse_right": has_jeonse_right,
        "risk_flags": flags,
    }


def evaluate_jeonse_safety(
    deposit_manwon: int,
    market_price_manwon: int,
    public_price_manwon: int = 0,
    prior_mortgage_manwon: int = 0,
    is_trust: bool = False,
    has_seizure: bool = False,
    is_illegal_building: bool = False,
    housing_type: str = "빌라/다세대",
) -> dict[str, Any]:
    """전세가율, 선순위 합산비율, 2026 HUG 126% 보증한도, 종합 위험점수(0~100) 및 등급을 계산합니다."""
    if deposit_manwon <= 0:
        return {"error": "보증금(deposit_manwon)은 0보다 커야 합니다."}

    mkt = max(market_price_manwon, 1)
    jeonse_ratio_pct = round((deposit_manwon / mkt) * 100, 1)
    combined_debt_manwon = deposit_manwon + max(prior_mortgage_manwon, 0)
    combined_ratio_pct = round((combined_debt_manwon / mkt) * 100, 1)

    hug_limit_manwon = int(round(public_price_manwon * 1.26)) if public_price_manwon > 0 else 0
    hug_excess_manwon = max(0, combined_debt_manwon - hug_limit_manwon) if hug_limit_manwon > 0 else 0
    hug_eligible = (
        not is_illegal_building
        and not has_seizure
        and (hug_limit_manwon == 0 or combined_debt_manwon <= hug_limit_manwon)
    )

    score = 100
    reasons: list[str] = []

    if combined_ratio_pct >= 90:
        score -= 40
        reasons.append(f"선순위+보증금 합산비율 {combined_ratio_pct}% (매매가 대비 90% 이상 — 깡통전세 고위험)")
    elif combined_ratio_pct >= 80:
        score -= 28
        reasons.append(f"선순위+보증금 합산비율 {combined_ratio_pct}% (위험 임계치 80% 초과)")
    elif combined_ratio_pct >= 70:
        score -= 14
        reasons.append(f"선순위+보증금 합산비율 {combined_ratio_pct}% (주의 구간 70~79%)")

    if hug_limit_manwon > 0 and combined_debt_manwon > hug_limit_manwon:
        score -= 25
        reasons.append(f"2026 HUG 보증보험 한도(공시가×126% = {hug_limit_manwon:,}만 원) {hug_excess_manwon:,}만 원 초과 → 보증가입 불가")

    if prior_mortgage_manwon > 0:
        score -= 10
        reasons.append(f"선순위 근저당 채권최고액 {prior_mortgage_manwon:,}만 원 존재")
    if is_trust:
        score -= 20
        reasons.append("신탁등기 물건 — 수탁자(신탁사) 서면동의 및 신탁원부 확인 필수")
    if has_seizure:
        score -= 35
        reasons.append("압류·가압류·경매개시결정 등 치명적 권리침해 이력 존재")
    if is_illegal_building:
        score -= 30
        reasons.append("위반건축물·근린생활시설 — 전세자금대출 및 HUG 보증보험 거절 대상")
    if any(k in housing_type for k in ["빌라", "다세대", "다가구", "오피스텔"]):
        score -= 5
        reasons.append(f"{housing_type} 유형은 아파트 대비 급매가 변동·시세 파악 편차가 큼")

    score = max(0, min(100, score))
    if has_seizure or is_illegal_building or score < 40:
        grade = "계약금지"
    elif score < 65:
        grade = "위험"
    elif score < 85:
        grade = "주의"
    else:
        grade = "안전"

    return {
        "deposit_manwon": deposit_manwon,
        "market_price_manwon": market_price_manwon,
        "public_price_manwon": public_price_manwon,
        "prior_mortgage_manwon": prior_mortgage_manwon,
        "jeonse_ratio_pct": jeonse_ratio_pct,
        "combined_debt_ratio_pct": combined_ratio_pct,
        "hug_126_limit_manwon": hug_limit_manwon,
        "hug_excess_manwon": hug_excess_manwon,
        "hug_insurance_likely_eligible": hug_eligible,
        "safety_score": score,
        "risk_grade": grade,
        "reasons": reasons or ["권리관계 및 보증금 비율 양호"],
    }


def audit_lease_clauses(contract_text: str) -> dict[str, Any]:
    """임대차계약서·특약 문구를 14대 전세사기 독소조항 규칙으로 전수 검사하고 법적 근거와 수정안을 제시합니다."""
    text = (contract_text or "").strip()
    if not text:
        return {"detected_count": 0, "findings": [], "note": "특약/계약서 본문이 입력되지 않았습니다."}

    findings = []
    for pid, pattern, severity, title, law_ref, safe_alt in TOXIC_CLAUSES:
        m = re.search(pattern, text)
        if m:
            findings.append({
                "rule_id": pid,
                "severity": severity,
                "title": title,
                "matched_snippet": m.group(0),
                "legal_basis": law_ref,
                "safe_replacement": safe_alt,
            })

    critical = sum(1 for f in findings if f["severity"] == "치명")
    high = sum(1 for f in findings if f["severity"] == "높음")
    return {
        "detected_count": len(findings),
        "critical_count": critical,
        "high_count": high,
        "findings": findings,
    }


def generate_safe_special_terms(
    risk_flags: list[str],
    deposit_manwon: int,
    move_in_date: str = "",
) -> dict[str, Any]:
    """탐지된 위험 요소에 맞춰 계약서에 그대로 복사해 넣을 수 있는 표준 안전 특약을 생성합니다."""
    move_str = move_in_date or "잔금 지급일"
    terms = [
        f"1. [권리변동 금지] 임대인은 {move_str} 다음 날까지 등기부상 근저당권·전세권 등 새로운 제한물권을 설정하지 않으며, 위반 시 본 계약은 즉시 해제되고 임대인은 수령한 금원 전액 및 위약금(계약금 상당액)을 반환한다.",
        f"2. [전세보증보험 조건부 해제] 본 계약은 임차인의 전세보증금 반환보증보험(HUG/SGI, 보증금 {deposit_manwon:,}만 원) 가입 승인을 조건으로 하며, 임대인 또는 목적물 하자로 가입 불가 시 계약은 무효로 하고 계약금 전액을 즉시 반환한다.",
        "3. [국세·지방세 완납] 임대인은 계약 체결 및 잔금 지급 시 국세·지방세 완납증명서를 제시하며, 미납 세금 존재 시 잔금에서 공제하거나 전액 변제 후 계약을 이행한다.",
        "4. [임차인 정보 제공 및 묵시적 갱신] 임대인은 보증보험 가입 및 전세대출 실행에 필요한 모든 서류와 현장 실사에 적극 협조한다.",
    ]
    joined_flags = " ".join(risk_flags or [])
    if "근저당" in joined_flags:
        terms.append("5. [선순위 근저당 상환 특약] 임대인은 잔금 수령과 동시에 등기부상 선순위 근저당권을 전액 상환·말소(또는 약속한 한도 이하 감액등기)하며, 미이행 시 잔금 지급을 유보하거나 계약을 해제한다.")
    if "신탁" in joined_flags:
        terms.append("6. [신탁부동산 특약] 본 계약은 수탁자(신탁회사)의 사전 서면 동의서 교부 및 신탁계좌로의 보증금 직접 입금을 조건으로 효력이 발생한다.")
    if "압류" in joined_flags or "경매" in joined_flags:
        terms.append("7. [권리침해 말소 선행] 잔금 지급 전 압류·가압류·경매기입등기가 완전히 말소되지 않을 경우 본 계약은 자동 해지되며 임대인은 계약금을 즉시 반환한다.")
    return {"deposit_manwon": deposit_manwon, "clause_count": len(terms), "copy_ready_clauses": terms}


def calculate_priority_repayment(
    region: str,
    deposit_manwon: int,
    auction_price_manwon: int = 0,
    prior_mortgage_manwon: int = 0,
) -> dict[str, Any]:
    """2026 주택임대차보호법 시행령 기준 소액임차인 최우선변제금 및 경매 배당 시뮬레이션을 계산합니다."""
    matched_key = "기타"
    for k in PRIORITY_REGIONS:
        if k != "기타" and k in (region or ""):
            matched_key = k
            break

    max_dep, top_pay, label = PRIORITY_REGIONS[matched_key]
    eligible_small_tenant = 0 < deposit_manwon <= max_dep
    protected_top = min(deposit_manwon, top_pay) if eligible_small_tenant else 0

    sim_auction = auction_price_manwon if auction_price_manwon > 0 else max(deposit_manwon, int(round(deposit_manwon * 0.85)))
    dividend_cap = int(round(sim_auction * 0.5))  # 주택 가액의 1/2 한도
    actual_top = min(protected_top, dividend_cap)
    remaining_auction = max(0, sim_auction - actual_top)
    after_mortgage = max(0, remaining_auction - max(prior_mortgage_manwon, 0))
    remaining_dep = max(0, deposit_manwon - actual_top)
    junior_recovery = min(remaining_dep, after_mortgage)
    total_estimated_recovery = actual_top + junior_recovery
    estimated_loss = max(0, deposit_manwon - total_estimated_recovery)

    return {
        "region_rule": label,
        "small_tenant_deposit_limit_manwon": max_dep,
        "statutory_max_priority_manwon": top_pay,
        "is_small_tenant_eligible": eligible_small_tenant,
        "assumed_auction_price_manwon": sim_auction,
        "priority_repayment_manwon": actual_top,
        "estimated_total_recovery_manwon": total_estimated_recovery,
        "estimated_loss_manwon": estimated_loss,
        "note": "최우선변제 기준일은 '임대차계약일'이 아니라 '선순위 담보물권(근저당) 설정일' 기준 법령을 적용하므로 근저당 설정 연도를 함께 확인해야 합니다.",
    }


def generate_negotiation_and_action_plan(
    risk_grade: str,
    key_issues: list[str],
    deposit_manwon: int,
    counterpart_type: str = "공인중개사",
) -> dict[str, Any]:
    """위험 등급별 카카오톡 협상 문안(중개사·임대인용), 단계별 행동 체크리스트, 공신력 상담처(132·HUG)를 제공합니다."""
    issues_txt = ", ".join(key_issues) if key_issues else "권리·보증보험 안전 확인"
    if risk_grade == "계약금지":
        kakao_msg = (
            f"[{counterpart_type}님 전달용] 확인 결과 해당 매물은 '{issues_txt}' 사유로 "
            f"보증금 {deposit_manwon:,}만 원 회수 및 전세보증보험 가입이 불가능한 위험 구간으로 확인되었습니다. "
            "가계약금(또는 계약) 진행을 보류하며, 위험 해소가 불가능할 시 입금한 금원 전액 반환을 정중히 요청드립니다."
        )
        steps = [
            "1단계(즉시 중단): 계약서 날인 및 추가 송금 절대 금지",
            "2단계(증빙 확보): 등기부등본 PDF·건축물대장·중개사 안내 카톡/문자 전량 캡처",
            "3단계(가계약금 회수 요청): 반환 거부 시 대한법률구조공단(132) 무료 상담 후 내용증명 발송",
        ]
    elif risk_grade == "위험":
        kakao_msg = (
            f"[{counterpart_type}님 전달용] 보증금 {deposit_manwon:,}만 원 기준 '{issues_txt}' 리스크가 확인되었습니다. "
            "계약 진행 전 ① HUG 보증한도 이내로 보증금 감액(또는 보증부 월세 전환), ② 선순위 근저당 잔금 동시 말소 특약, "
            "③ '보증보험 거절 시 계약금 전액 반환' 특약 3가지를 반영해 주실 수 있을지 임대인 측 확인 부탁드립니다."
        )
        steps = [
            "1단계(조건 변경 협상): 보증금을 HUG 126% 한도 이하로 감액하거나 선순위 근저당 말소 특약 관철",
            "2단계(세금 확인): 계약 당일 임대인 국세·지방세 완납증명서 확인",
            "3단계(사전 심사): 은행·HUG 안심전세 앱에서 보증보험 가입 가능 물건 사전 조회 후 계약",
        ]
    else:
        kakao_msg = (
            f"[{counterpart_type}님 전달용] 보증금 {deposit_manwon:,}만 원 계약과 관련해 권리변동 금지·보증보험 가입 조건부 해제·"
            "국세 완납 확인 표준 안전 특약 3종을 계약서 특약란에 반영하여 안전하게 진행하고자 합니다."
        )
        steps = [
            "1단계(당일 열람): 계약 당일·잔금 당일 오전 등기부등본 재열람",
            "2단계(대항력 확보): 잔금 당일 18시 이전 전입신고(정부24/주민센터) + 확정일자 즉시 발급",
            "3단계(보증 가입): 입주 후 1개월 내 HUG 또는 HF·SGI 전세보증보험 가입 완료",
        ]

    return {
        "risk_grade": risk_grade,
        "counterpart_type": counterpart_type,
        "kakaotalk_negotiation_script": kakao_msg,
        "action_checklist": steps,
        "official_support_contacts": {
            "대한법률구조공단_무료법률상담": "국번없이 132",
            "HUG_전세보증보험_안심전세": "1566-9009",
            "전세피해지원센터_상담": "1533-8119",
            "부동산_불법중개_신고": "국토교통부 1599-0001 / 관할 시·군·구청",
        },
    }


def full_jeonse_diagnosis(
    raw_registry_text: str = "",
    contract_text: str = "",
    deposit_manwon: int = 0,
    market_price_manwon: int = 0,
    public_price_manwon: int = 0,
    prior_mortgage_manwon: int = -1,
    region: str = "서울",
    housing_type: str = "빌라/다세대",
    is_illegal_building: bool = False,
) -> dict[str, Any]:
    """등기부등본·계약서·시세·지역 정보를 통합 분석해 7대 도구 결과를 한 번에 반환하는 종합 전세안전 진단 리포트입니다."""
    reg = parse_registry_text(raw_registry_text) if raw_registry_text.strip() else {
        "is_trust": False, "seizure_or_auction_flags": [], "total_prior_mortgage_manwon": 0, "risk_flags": []
    }
    effective_prior = prior_mortgage_manwon if prior_mortgage_manwon >= 0 else reg.get("total_prior_mortgage_manwon", 0)
    is_trust = bool(reg.get("is_trust", False))
    has_seizure = bool(reg.get("seizure_or_auction_flags"))

    safety = evaluate_jeonse_safety(
        deposit_manwon=deposit_manwon,
        market_price_manwon=market_price_manwon,
        public_price_manwon=public_price_manwon,
        prior_mortgage_manwon=effective_prior,
        is_trust=is_trust,
        has_seizure=has_seizure,
        is_illegal_building=is_illegal_building,
        housing_type=housing_type,
    ) if deposit_manwon > 0 and market_price_manwon > 0 else {"risk_grade": "주의", "reasons": []}

    clause_audit = audit_lease_clauses(contract_text)
    flags = list(reg.get("risk_flags", [])) + [f["title"] for f in clause_audit.get("findings", [])]
    if is_illegal_building:
        flags.append("위반건축물")
    if safety.get("hug_excess_manwon", 0) > 0:
        flags.append(f"HUG_한도초과_{safety['hug_excess_manwon']}만원")

    # Elevate grade if fatal toxic clauses exist
    grade = safety.get("risk_grade", "주의")
    if clause_audit.get("critical_count", 0) > 0 and grade == "안전":
        grade = "위험"
    elif clause_audit.get("critical_count", 0) >= 2:
        grade = "계약금지"

    special_terms = generate_safe_special_terms(flags, deposit_manwon)
    priority = calculate_priority_repayment(region, deposit_manwon, int(round(market_price_manwon * 0.7)) if market_price_manwon else 0, effective_prior)
    action = generate_negotiation_and_action_plan(grade, flags or safety.get("reasons", []), deposit_manwon)

    return {
        "summary_risk_grade": grade,
        "registry_analysis": reg,
        "jeonse_safety": safety,
        "toxic_clause_audit": clause_audit,
        "priority_repayment_2026": priority,
        "recommended_special_terms": special_terms,
        "negotiation_and_action": action,
    }
