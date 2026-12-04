"""HouseGuard MCP (집지킴이 MCP) Streamable HTTP server for Be My Agent Builder."""
from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP

import core

PORT = int(os.environ.get("PORT", "8000"))

mcp = FastMCP(
    "houseguard-mcp",
    host="0.0.0.0",
    port=PORT,
    stateless_http=True,
)


@mcp.tool()
def parse_registry_text(raw_text: str) -> dict[str, Any]:
    """등기부등본(표제부·갑구·을구) 원문 텍스트에서 주소, 소유자(법인 여부), 신탁등기, 압류/가압류/경매개시결정, 선순위 근저당 채권최고액 합계, 선순위 전세권을 정밀 추출합니다."""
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
) -> dict[str, Any]:
    """보증금, 매매시세, 공시가격, 선순위 근저당(단위: 만원)으로 전세가율, 선순위 합산비율, 2026 HUG 126% 전세보증보험 한도 초과 여부, 안전점수(0~100) 및 4단계 위험등급(안전/주의/위험/계약금지)을 산출합니다."""
    return core.evaluate_jeonse_safety(
        deposit_manwon=deposit_manwon,
        market_price_manwon=market_price_manwon,
        public_price_manwon=public_price_manwon,
        prior_mortgage_manwon=prior_mortgage_manwon,
        is_trust=is_trust,
        has_seizure=has_seizure,
        is_illegal_building=is_illegal_building,
        housing_type=housing_type,
    )


@mcp.tool()
def audit_lease_clauses(contract_text: str) -> dict[str, Any]:
    """임대차계약서 및 특약 문구를 14대 전세사기 독소조항(전입신고 금지·익일 근저당·신탁 동의 누락·보증보험 회피·위반건축물 감수 등) 기준으로 진단하고 주택임대차보호법 조문 및 안전 대체 특약을 제시합니다."""
    return core.audit_lease_clauses(contract_text)


@mcp.tool()
def generate_safe_special_terms(
    risk_flags: list[str],
    deposit_manwon: int,
    move_in_date: str = "",
) -> dict[str, Any]:
    """탐지된 권리·계약 위험 플래그에 맞추어 계약서에 바로 복사해 넣을 수 있는 한국어 표준 안전 특약 세트를 생성합니다."""
    return core.generate_safe_special_terms(risk_flags, deposit_manwon, move_in_date)


@mcp.tool()
def calculate_priority_repayment(
    region: str,
    deposit_manwon: int,
    auction_price_manwon: int = 0,
    prior_mortgage_manwon: int = 0,
) -> dict[str, Any]:
    """2026 주택임대차보호법 시행령 기준으로 지역(서울/과밀억제/광역시/기타 등)과 보증금(만원)에 따른 소액임차인 최우선변제금 및 경매 낙찰가별 예상 배당 회수액·손실액을 계산합니다."""
    return core.calculate_priority_repayment(region, deposit_manwon, auction_price_manwon, prior_mortgage_manwon)


@mcp.tool()
def generate_negotiation_and_action_plan(
    risk_grade: str,
    key_issues: list[str],
    deposit_manwon: int,
    counterpart_type: str = "공인중개사",
) -> dict[str, Any]:
    """위험등급과 핵심 이슈에 맞춘 공인중개사·임대인 전달용 카카오톡 협상 문안, 단계별 대처 체크리스트, 대한법률구조공단(132)·HUG(1566-9009)·전세피해지원센터(1533-8119) 연락처를 생성합니다."""
    return core.generate_negotiation_and_action_plan(risk_grade, key_issues, deposit_manwon, counterpart_type)


@mcp.tool()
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
    """등기부등본 원문, 계약 특약, 보증금·시세·공시가격(만원), 지역 정보를 한 번에 통합 분석하여 최종 위험등급, HUG 보증한도, 최우선변제 시뮬레이션, 맞춤 안전특약, 카톡 협상 문안을 원스톱 반환합니다."""
    return core.full_jeonse_diagnosis(
        raw_registry_text=raw_registry_text,
        contract_text=contract_text,
        deposit_manwon=deposit_manwon,
        market_price_manwon=market_price_manwon,
        public_price_manwon=public_price_manwon,
        prior_mortgage_manwon=prior_mortgage_manwon,
        region=region,
        housing_type=housing_type,
        is_illegal_building=is_illegal_building,
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
