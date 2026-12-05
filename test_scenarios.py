"""집지킴이 엔진 검증: 연습 사례, 오탐 방지, 경계값, 2회 반복 동일성, 실제 HTTP 호출.

실행: python test_scenarios.py          (엔진만)
      python test_scenarios.py --live   (서버를 띄워 /mcp 로 실제 호출까지)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

import core

PASS = 0
FAIL: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(f"{name} {detail}")
    print(("  통과 " if cond else "  실패 ") + name + (f" — {detail}" if detail and not cond else ""))


def run_case(key: str) -> dict:
    c = core.SAMPLE_CASES[key]
    return getattr(core, c["tool"])(**c["inputs"])


def test_samples() -> None:
    print("[1] 연습 사례 A~E")
    a, b, c, d, e = (run_case(k) for k in "ABCDE")
    check("A 계약금지", a["summary_risk_grade"] == "계약금지")
    check("A 보증보험 한도 초과 6,440만", a["jeonse_safety"]["hug"]["excess_manwon"] == 6440)
    check("A 독소 특약 3건(치명 2)", a["toxic_clause_audit"]["detected_count"] == 3 and a["toxic_clause_audit"]["critical_count"] == 2)
    check("B 계약금지·신탁·경매", b["summary_risk_grade"] == "계약금지" and b["registry_analysis"]["is_trust"]
          and b["registry_analysis"]["seizure_or_auction"][0]["type"] == "임의경매개시결정")
    check("C 안전", c["summary_risk_grade"] == "안전")
    check("C 말소된 근저당은 세지 않음", c["registry_analysis"]["total_prior_mortgage_manwon"] == 0
          and c["registry_analysis"]["cancelled_entries_ignored"] == ["을구 1번"])
    check("C 보호 특약을 문제로 잡지 않음", c["toxic_clause_audit"]["detected_count"] == 0)
    check("D 잔금 보류", d["verdict"] == "잔금 보류" and "15,600만 원" in d["changes"][0]["what"])
    check("E 소액임차인 아님(2019년 근저당)", e["is_small_tenant_eligible"] is False and "trap_warning" in e)
    check("E 예상 손실 6,200만", e["auction_simulation"]["estimated_loss_manwon"] == 6200)


def test_clause_precision() -> None:
    print("[2] 특약 검사 — 잡아야 할 것과 잡으면 안 되는 것")
    safe = [
        "임대인은 임차인의 전세자금대출 실행에 협조한다.",
        "임대인은 잔금과 동시에 근저당을 말소한다.",
        "임대인은 잔금일 다음 날까지 근저당권을 설정하지 않는다.",
        "보증보험 가입이 거절되면 계약은 무효로 하고 계약금을 반환한다.",
        "임대인은 잔금 당일 전입신고에 협조한다.",
        "임대인은 계약일에 국세 납세증명서를 제출한다.",
        "통상적인 마모는 원상복구 범위에서 제외한다.",
    ]
    for s in safe:
        check(f"정상 문장 통과: {s[:22]}", core.audit_lease_clauses(s)["detected_count"] == 0)
    bad = {
        "전입신고는 잔금 후 한 달 뒤로 미룬다.": "NO_MOVE_IN",
        "임대인이 잔금일에 대출을 받아 근저당을 설정하는 것에 동의한다.": "NEXT_DAY_MORTGAGE",
        "보증보험 가입 불가 시 임대인은 책임지지 않는다.": "NO_INSURANCE",
        "신탁 물건이나 수탁자 동의 없이 위탁자와 계약한다.": "TRUST_NO_CONSENT",
        "임차인은 대항력과 우선변제권을 포기한다.": "PRIORITY_WAIVER",
        "계약금은 어떠한 경우에도 반환하지 않는다.": "DEPOSIT_FORFEIT",
        "근린생활시설임을 알고 계약하며 이의를 제기하지 않는다.": "ILLEGAL_UNIT",
        "임대인이 주택을 매도하는 경우 임차인에게 통지 없이 할 수 있다.": "LANDLORD_CHANGE_SILENT",
        "원상복구는 벽지 장판 노후 포함 일체 임차인이 부담한다.": "EXCESS_RESTORE",
    }
    for s, rid in bad.items():
        found = [f["rule_id"] for f in core.audit_lease_clauses(s)["findings"]]
        check(f"탐지 {rid}", found == [rid], str(found))


def test_edges() -> None:
    print("[3] 경계값·입력 실수")
    r = core.evaluate_jeonse_safety(230_000_000, 240_000_000, 160_000_000)
    check("원 단위 입력 자동 보정", r["hug"]["limit_manwon"] == 20160 and len(r["input_notes"]) == 3)
    check("보증금 0 → 안내", "error" in core.evaluate_jeonse_safety(0, 20000))
    check("빈 입력 → 판정 보류", core.full_jeonse_diagnosis()["summary_risk_grade"] == "판정 보류")
    check("빈 등기부 → 안내", "error" in core.parse_registry_text(""))
    check("잔금일이 계약일보다 빠름 → 안내", "error" in core.build_contract_timeline("2027-01-15", "2026-12-20"))
    t = core.build_contract_timeline("2026-12-20", "2027-01-15", 24, 23000)
    labels = {s.get("label"): s["when"] for s in t["steps"]}
    check("대항력 발생일 = 잔금 다음 날", labels["다음 날 0시 — 대항력 발생"].startswith("2027-01-16"))
    check("보증보험 마감 = 잔금 + 12개월", labels["보증보험 신청 마감"].startswith("2028-01-15"))
    check("임대차 신고 기한 = 계약 + 30일", labels["임대차 신고 기한"].startswith("2027-01-19"))
    check("서울 현행 기준", core.calculate_priority_repayment("서울 관악구", 16500)["priority_repayment_max_manwon"] == 5500)
    check("서울 16,501만은 대상 아님", core.calculate_priority_repayment("서울", 16501)["is_small_tenant_eligible"] is False)
    check("2021년 근저당 → 5,000만 한도", core.calculate_priority_repayment("서울", 9000, first_lien_date="2022-03-02")["priority_repayment_max_manwon"] == 5000)
    check("2016년 근저당 → 범위 밖 안내", core.calculate_priority_repayment("서울", 9000, first_lien_date="2016-01-05")["is_small_tenant_eligible"] is None)
    check("경기 광주는 광역시 등 권역", core.classify_region("경기도 광주시") == "광역")
    check("부천은 과밀억제권역", core.classify_region("경기도 부천시 서어동") == "과밀")
    check("낙찰가 1/2 한도", core.calculate_priority_repayment("서울", 5000, auction_price_manwon=8000)
          ["auction_simulation"]["order"][0].endswith("4,000만 원"))
    for raw, want in [("2억 3천", 23000), ("1억 8,000만원", 18000), ("금120,000,000원", 12000), ("5500만원", 5500)]:
        check(f"금액 읽기 {raw}", core._parse_krw_amount(raw) == want)
    masked = core.parse_registry_text("[갑구]\n1 소유권보존 2019년3월4일 소유자 김가나 800101-1234567 서울")
    check("주민등록번호는 결과에 남기지 않음", "1234567" not in json.dumps(masked, ensure_ascii=False))


def test_determinism() -> None:
    print("[4] 같은 입력 → 같은 결과 (각 사례 3회)")
    for k in core.SAMPLE_CASES:
        outs = {json.dumps(run_case(k), ensure_ascii=False, sort_keys=True) for _ in range(3)}
        check(f"사례 {k} 3회 동일", len(outs) == 1)


def test_live() -> None:
    print("[5] 실제 HTTP 호출 (/mcp)")
    env = dict(os.environ, PORT="8765", PYTHONUTF8="1")
    proc = subprocess.Popen([sys.executable, "server.py"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        def rpc(method: str, params: dict, rid: int) -> dict:
            req = urllib.request.Request(
                "http://127.0.0.1:8765/mcp",
                data=json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode(),
                headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            )
            body = urllib.request.urlopen(req, timeout=15).read().decode()
            for line in body.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:])
            return json.loads(body)

        for _ in range(40):
            try:
                rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}, 1)
                break
            except Exception:
                time.sleep(0.5)
        tools = rpc("tools/list", {}, 2)["result"]["tools"]
        check("도구 11개 노출", len(tools) == 11, str(len(tools)))
        sample = rpc("tools/call", {"name": "get_sample_case", "arguments": {"case_id": "A"}}, 3)["result"]
        inputs = json.loads(sample["content"][0]["text"])["inputs"]
        diag = rpc("tools/call", {"name": "full_jeonse_diagnosis", "arguments": inputs}, 4)["result"]
        check("HTTP로 사례 A → 계약금지", json.loads(diag["content"][0]["text"])["summary_risk_grade"] == "계약금지")
    finally:
        proc.terminate()


if __name__ == "__main__":
    test_samples()
    test_clause_precision()
    test_edges()
    test_determinism()
    if "--live" in sys.argv:
        test_live()
    print(f"\n통과 {PASS}건, 실패 {len(FAIL)}건")
    for f in FAIL:
        print("  -", f)
    sys.exit(1 if FAIL else 0)
