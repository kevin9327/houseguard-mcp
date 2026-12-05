# 집지킴이 MCP (HouseGuard MCP)

전·월세 계약을 **계약 전 → 계약일 → 잔금일 → 다음 날 0시**까지 따라가며 점검하는 MCP 서버입니다.
모든 계산은 규칙 기반이라 같은 입력에는 항상 같은 결과가 나옵니다. 외부 API 키가 필요 없습니다.

## 도구 (11종)

| 도구 | 하는 일 |
|---|---|
| `full_jeonse_diagnosis` | 등기부·특약·금액을 한 번에 받아 등급, 이유, 보증보험 한도, 넣을 특약, 보낼 메시지까지 |
| `compare_registry_snapshots` | 계약일 등기부와 잔금 직전 등기부를 비교해 새 근저당·압류·신탁·소유자 변경을 찾음 |
| `build_contract_timeline` | 계약일·잔금일로 날짜별 할 일과 법정 기한(신고, 대항력 발생, 보증보험 마감, 갱신 통지) 생성 |
| `parse_registry_text` | 등기부에서 살아 있는 권리만 추출 (`N번 ○○말소`로 지워진 항목 제외) |
| `evaluate_jeonse_safety` | 전세가율, 보증보험 한도, 보험에 들 수 있는 최대 보증금, 감점 내역 |
| `audit_lease_clauses` | 불리한 특약 14종 탐지 + 근거 + 바꿔 쓸 문구 (보호 문장은 잡지 않음) |
| `calculate_priority_repayment` | 최우선변제·경매 배당 계산. 기준표를 **가장 먼저 설정된 근저당 날짜**로 고름 |
| `generate_safe_special_terms` | 계약서 특약란에 옮겨 적을 문장 |
| `generate_negotiation_and_action_plan` | 상대에게 보낼 메시지 초안, 다음 행동, 무료 상담 연락처 |
| `list_sample_cases` / `get_sample_case` | 등기부 없이 써 볼 수 있는 연습 사례 A~E (모두 지어낸 주소·이름) |

## 실행

```
pip install -r requirements.txt
python server.py                 # http://0.0.0.0:8000/mcp (Streamable HTTP, stateless)
python test_scenarios.py --live  # 엔진 51건 + 실제 HTTP 호출 2건
```

## 기준

- 주택임대차보호법 제3조·제3조의2·제3조의3·제6조·제8조·제10조, 같은 법 시행령 제10조·제11조와 개정 부칙(2018-09-18, 2021-05-11, 2023-02-21 시행분)
- 주택도시보증공사 전세보증금반환보증 가입 기준(담보인정비율 90%, 비아파트 주택가격 = 공시가격 × 140%)
- 결과는 참고용 점검이며 법률 자문이 아닙니다.
