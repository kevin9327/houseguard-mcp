# 집지킴이 MCP (HouseGuard MCP)

전세·월세 임대차 계약 직전 **등기부등본 권리분석 · 2026 HUG 126% 보증보험 한도 판정 · 14대 독소조항 감사 · 2026 소액임차인 최우선변제 시뮬레이션 · 맞춤 안전특약 및 카톡 협상 문안 생성**을 100% 결정론적으로 수행하는 Streamable HTTP MCP 서버입니다.

## 제공 MCP 도구 (7종)
1. `parse_registry_text` — 등기부등본(표제부·갑구·을구) 원문에서 신탁, 압류/가압류/경매, 선순위 근저당 채권최고액 자동 추출
2. `evaluate_jeonse_safety` — 전세가율, 선순위 합산비율, 공시가격 × 126% HUG 보증한도, 종합 위험등급(`안전/주의/위험/계약금지`) 산출
3. `audit_lease_clauses` — 14대 전세사기 독소조항 탐지 및 주택임대차보호법 조문·대체 특약 제시
4. `generate_safe_special_terms` — 위험 요소 맞춤형 계약서 삽입용 표준 안전특약 생성
5. `calculate_priority_repayment` — 2026 주택임대차보호법 시행령 기준 소액임차인 최우선변제금 및 경매 배당 시뮬레이션
6. `generate_negotiation_and_action_plan` — 위험등급별 중개사·임대인 카톡 협상 문안 및 132/HUG 대응 체크리스트 생성
7. `full_jeonse_diagnosis` — 위 6개 분석을 원스톱 실행하는 통합 진단 도구

## 실행 환경
- Transport: MCP Streamable HTTP (`stateless_http=True`, `/mcp`, Port `8000`)
- 외부 유료 API 키 불필요 (순수 규칙 기반 결정론적 엔진)
