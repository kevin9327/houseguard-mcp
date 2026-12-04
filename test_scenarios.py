"""Comprehensive scenario, determinism (2x), and live Streamable HTTP tests for houseguard-mcp."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

import core


SCENARIOS = [
    {
        "name": "S1_서울_빌라_HUG초과_익일근저당_독소특약",
        "kwargs": {
            "raw_registry_text": "소재지: 서울특별시 강서구 화곡동 123-4 202호\n소유자: 홍길동\n을구 1번 근저당권설정 채권최고액 금 9,600만원",
            "contract_text": "특약: 전입신고는 임대인 요청 시 일주일 유예하며, 잔금일 근저당 추가 설정에 이의 제기하지 않고 보증보험 가입은 협조하지 않는다.",
            "deposit_manwon": 23000,
            "market_price_manwon": 24000,
            "public_price_manwon": 16000,
            "region": "서울",
            "housing_type": "빌라/다세대",
        },
        "expect_grade": "계약금지",
    },
    {
        "name": "S2_신탁부동산_수탁자동의누락_임의경매",
        "kwargs": {
            "raw_registry_text": "소재지: 인천광역시 미추홀구 주안동 55-1\n소유자: (주)미래신탁\n갑구 3번 신탁등기 (신탁원부 제2025-11호)\n갑구 5번 임의경매개시결정\n을구 1번 근저당권설정 채권최고액 금 1억 2,000만원",
            "contract_text": "신탁 물건이나 위탁자 단독 체결하고 신탁원부 확인 생략한다.",
            "deposit_manwon": 14000,
            "market_price_manwon": 21000,
            "public_price_manwon": 15000,
            "region": "인천",
            "housing_type": "빌라/다세대",
        },
        "expect_grade": "계약금지",
    },
    {
        "name": "S3_청년_월세_소액임차인_서울_안전물건",
        "kwargs": {
            "raw_registry_text": "소재지: 서울특별시 관악구 봉천동 88-9\n소유자: 김철수\n제한물권 없음",
            "contract_text": "통상 사용 마모는 임대인 부담이며 HUG 보증보험 미가입 시 무효로 한다.",
            "deposit_manwon": 5000,
            "market_price_manwon": 22000,
            "public_price_manwon": 16000,
            "region": "서울",
            "housing_type": "원룸/다가구",
        },
        "expect_grade": "안전",
    },
    {
        "name": "S4_빌라_깡통84퍼센트_원상복구독소_위험구간",
        "kwargs": {
            "raw_registry_text": "소재지: 경기도 수원시 팔달구 인계동 11-2\n소유자: (주)스마트하우징",
            "contract_text": "원상복구는 벽지 장판 노후 포함 일체 임차인이 부담한다.",
            "deposit_manwon": 18500,
            "market_price_manwon": 22000,
            "public_price_manwon": 14000,
            "region": "과밀억제",
            "housing_type": "빌라/다세대",
            "is_illegal_building": False,
        },
        "expect_grade": "위험",
    },
    {
        "name": "S5_부산_아파트_주의구간_세금완납회피",
        "kwargs": {
            "raw_registry_text": "소재지: 부산광역시 해운대구 좌동 777\n소유자: 이영희\n을구 1번 근저당권설정 채권최고액 금 1억 1,000만원",
            "contract_text": "국세·지방세 완납증명은 별도 확인 않고 추후 정산한다.",
            "deposit_manwon": 22000,
            "market_price_manwon": 45000,
            "public_price_manwon": 32000,
            "region": "부산",
            "housing_type": "아파트",
        },
        "expect_grade": "주의",
    },
]


def _mcp_post(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8")
        ctype = resp.headers.get("Content-Type", "")
        if "text/event-stream" in ctype:
            for line in raw.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
        return json.loads(raw)


def main() -> None:
    # 1. Run 5 domain scenarios twice to verify byte-for-byte determinism
    for sc in SCENARIOS:
        res1 = core.full_jeonse_diagnosis(**sc["kwargs"])
        res2 = core.full_jeonse_diagnosis(**sc["kwargs"])
        assert json.dumps(res1, sort_keys=True, ensure_ascii=False) == json.dumps(res2, sort_keys=True, ensure_ascii=False), (
            f"Determinism failed for {sc['name']}"
        )
        grade = res1["summary_risk_grade"]
        assert grade == sc["expect_grade"], f"{sc['name']}: expected {sc['expect_grade']}, got {grade}"
        print(f"[PASS 2x] {sc['name']} -> grade={grade}, clauses={res1['toxic_clause_audit']['detected_count']}")

    # 2. Live local Streamable HTTP /mcp check
    port = 18765
    env = os.environ.copy()
    env["PORT"] = str(port)
    proc = subprocess.Popen(
        [sys.executable, os.path.join(os.path.dirname(__file__), "server.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        endpoint = f"http://127.0.0.1:{port}/mcp"
        init_res = None
        for _ in range(30):
            try:
                init_res = _mcp_post(endpoint, {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    },
                })
                break
            except Exception:
                time.sleep(0.3)
        assert init_res and "result" in init_res, f"MCP initialize failed: {init_res}"

        tools_res = _mcp_post(endpoint, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = [t["name"] for t in tools_res["result"]["tools"]]
        assert len(tools) == 7, f"Expected 7 tools, got {len(tools)}: {tools}"
        print(f"[PASS MCP tools/list] {len(tools)} tools: {tools}")

        call_res = _mcp_post(endpoint, {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "full_jeonse_diagnosis", "arguments": SCENARIOS[0]["kwargs"]},
        })
        assert not call_res["result"].get("isError"), f"MCP tool call failed: {call_res}"
        print("[PASS MCP tools/call] full_jeonse_diagnosis succeeded over live Streamable HTTP!")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
