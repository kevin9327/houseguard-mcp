"""집지킴이 MCP (HouseGuard MCP) — Streamable HTTP 서버."""
from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP

import core

PORT = int(os.environ.get("PORT", "8000"))

mcp = FastMCP(
    "houseguard-mcp",
    instructions=(
        "전·월세 계약을 계약 전부터 잔금 다음 날까지 점검하는 도구 모음입니다. 금액은 모두 만원 단위 정수입니다"
        "(2억 3천만 원 = 23000). 등기부가 없는 사용자는 list_sample_cases의 연습 사례로 먼저 써 볼 수 있습니다."
    ),
    host="0.0.0.0",
    port=PORT,
    stateless_http=True,
)


@mcp.tool()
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
    """[종합 진단] 계약해도 되는지 한 번에 판정합니다. 등기부 원문, 특약 문구, 보증금·매매 시세·공시가격(만원)을 받아
    위험 등급(안전/주의/위험/계약금지), 이유, 보증보험 한도, 경매 시 회수액, 계약서에 넣을 특약, 상대에게 보낼 메시지를 돌려줍니다.
    모르는 값은 비워 두면 missing_inputs에 무엇이 빠졌는지 알려 줍니다. prior_mortgage_manwon을 -1로 두면 등기부에서 읽은 값을 씁니다."""
    return core.full_jeonse_diagnosis(
        raw_registry_text, contract_text, deposit_manwon, market_price_manwon, public_price_manwon,
        prior_mortgage_manwon, region, housing_type, is_illegal_building, prior_tenant_deposits_manwon,
    )


@mcp.tool()
def compare_registry_snapshots(before_text: str, after_text: str) -> dict[str, Any]:
    """[잔금일 확인] 계약일에 본 등기부(before_text)와 잔금 직전에 다시 뗀 등기부(after_text)를 비교합니다.
    그 사이 새로 생긴 근저당·압류·신탁·소유자 변경을 찾아 '잔금 보류 / 진행 가능 / 변동 없음'으로 답합니다."""
    return core.compare_registry_snapshots(before_text, after_text)


@mcp.tool()
def build_contract_timeline(
    contract_date: str,
    balance_date: str,
    lease_months: int = 24,
    deposit_manwon: int = 0,
    monthly_rent_manwon: int = 0,
) -> dict[str, Any]:
    """[일정표] 계약일과 잔금일(YYYY-MM-DD)을 받아 날짜별 할 일과 법정 기한을 만듭니다:
    임대차 신고 기한, 잔금일 등기부 재확인, 대항력 발생 시각, 보증보험 신청 마감, 갱신 통지 기간, 만기."""
    return core.build_contract_timeline(contract_date, balance_date, lease_months, deposit_manwon, monthly_rent_manwon)


@mcp.tool()
def parse_registry_text(raw_text: str) -> dict[str, Any]:
    """[등기부 읽기] 등기사항전부증명서 텍스트에서 현재 소유자, 살아 있는 근저당(설정일·채권최고액), 압류·가압류·경매,
    신탁, 임차권등기를 뽑습니다. 'N번 근저당권설정등기말소'로 지워진 항목은 제외합니다."""
    return core.parse_registry_text(raw_text)


@mcp.tool()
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
    """[보증금 안전도] 보증금·시세·공시가격·선순위 채권(만원)으로 전세가율, 보증보험(HUG) 가입 가능 여부와 한도,
    보험에 들 수 있는 최대 보증금, 안전 점수와 감점 내역을 계산합니다. 다가구는 먼저 들어온 세입자 보증금 합계를
    prior_tenant_deposits_manwon에 넣습니다."""
    return core.evaluate_jeonse_safety(
        deposit_manwon, market_price_manwon, public_price_manwon, prior_mortgage_manwon,
        is_trust, has_seizure, is_illegal_building, housing_type, prior_tenant_deposits_manwon,
    )


@mcp.tool()
def audit_lease_clauses(contract_text: str) -> dict[str, Any]:
    """[특약 검사] 계약서 특약을 문장 단위로 읽어 임차인에게 불리한 조항 14종(전입신고 지연, 잔금 후 추가 근저당 허용,
    보증보험 비협조, 신탁 동의 누락, 우선변제권 포기 등)을 찾고, 법적 근거와 바꿔 쓸 문구를 줍니다.
    임차인을 보호하는 문장(예: '근저당을 설정하지 않는다')은 문제로 잡지 않습니다."""
    return core.audit_lease_clauses(contract_text)


@mcp.tool()
def calculate_priority_repayment(
    region: str,
    deposit_manwon: int,
    auction_price_manwon: int = 0,
    prior_mortgage_manwon: int = 0,
    first_lien_date: str = "",
) -> dict[str, Any]:
    """[경매 시 회수액] 소액임차인 최우선변제 대상인지와, 낙찰가(만원)를 가정했을 때 배당 순서별 회수액·손실액을 계산합니다.
    기준표는 계약일이 아니라 가장 먼저 설정된 근저당 날짜(first_lien_date, YYYY-MM-DD)로 고르므로,
    '지금 기준으로는 소액임차인인데 이 집에서는 아닌' 경우를 잡아냅니다."""
    return core.calculate_priority_repayment(region, deposit_manwon, auction_price_manwon, prior_mortgage_manwon, first_lien_date)


@mcp.tool()
def generate_safe_special_terms(risk_flags: list[str], deposit_manwon: int, move_in_date: str = "") -> dict[str, Any]:
    """[특약 만들기] 발견된 위험(근저당, 신탁, 압류, 위반건축물, 다가구 등)에 맞춰 계약서 특약란에 그대로 옮겨 적을 문장을 만듭니다."""
    return core.generate_safe_special_terms(risk_flags, deposit_manwon, move_in_date)


@mcp.tool()
def generate_negotiation_and_action_plan(
    risk_grade: str,
    key_issues: list[str],
    deposit_manwon: int,
    counterpart_type: str = "공인중개사",
) -> dict[str, Any]:
    """[메시지·행동 계획] 위험 등급(안전/주의/위험/계약금지)에 맞춰 중개사나 임대인에게 보낼 메시지 초안,
    다음에 할 일, 무료 상담 연락처(132, 1533-8119 등)를 만듭니다."""
    return core.generate_negotiation_and_action_plan(risk_grade, key_issues, deposit_manwon, counterpart_type)


@mcp.tool()
def list_sample_cases() -> dict[str, Any]:
    """[연습 사례 목록] 등기부가 없어도 바로 써 볼 수 있는 지어낸 사례 5개(A~E)의 제목과 줄거리를 보여 줍니다."""
    return core.list_sample_cases()


@mcp.tool()
def get_sample_case(case_id: str) -> dict[str, Any]:
    """[연습 사례 불러오기] 사례 A~E 중 하나의 입력값과, 그 입력을 넣어 실행할 도구 이름(run_tool)을 돌려줍니다.
    받은 inputs를 run_tool에 그대로 넣어 실행하세요."""
    return core.get_sample_case(case_id)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
