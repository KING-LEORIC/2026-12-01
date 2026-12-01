"""Day32 단계별 검증. 서버의 필수 안전 정책과 별도로 결과를 검사한다."""

# 최종 에이전트 응답과 모델 답변·RAG 결과 스키마를 검증하기 위해 가져옴
# - AskResponse : 원시 응답 딕셔너리를 정식 응답 모델로 역직렬화·검증하기 위한 스키마
# - ModelAnswer : 본문 인용과 source_ids 일치 여부를 검증할 때 citation_ids에 전달하는 모델 답변 스키마
# - RagResult : RAG 도구 결과 구조 참조 및 검증 스키마 일관성 유지를 위해 가져온 심볼
from app.schemas.agent import AskResponse, ModelAnswer, RagResult

# 응답 본문의 [RPT-번호] 인용과 source_ids 목록의 정합성을 대조하기 위해 가져옴
# - citation_ids : 모델 답변 본문에 등장한 인용 ID와 실제 출처 집합이 일치하는지 검사하는 검증 함수
from app.services.validator import citation_ids

# 조건 불충족 시 표준 검증 실패 예외를 즉시 발생시키기 위해 가져옴
# - require : 불리언 조건이 거짓일 때 지정된 오류 코드와 함께 검증을 중단하는 단언 헬퍼
from tools.common import require

# 미구현 과제 지점을 실행 시점에 식별하기 위해 가져옴
# - todo (별칭 __todo__) : 미완성 검증 항목(중복 Trace ID 검사 등)을 표시하는 과제용 마커
from tools.todo import todo as __todo__

"""
Day32 에이전트 실행 결과 단계별 검증 모듈.
서버의 필수 안전 정책과는 별개로, 테스트·평가 단계에서
도구 호출 순서(sequential), 실행 예산(execution_budget),
응답·인용·추적 무결성(verify_answer)을 사후 검증하는 구조.
"""


def sequential(out):
    """
    제목 검색 후 상세 조회로 이어지는 2단계 연쇄 도구 호출의 정합성을 검증.
    선행 검색의 첫 번째 보고서 ID를 후속 상세 조회가 정확히 이어받았는지와
    Trace 상의 실행 순서가 역전되지 않았는지를 확인하기 위함.
    """
    # title 결과와 detail 결과의 호출 ID를 Trace에 연결한다.
    # 성공('found') 상태로 끝난 제목 검색 결과와 상세 조회 결과만 추려 의존성 대조 대상 확보
    titles = [
        x
        for x in out.tool_results
        if x.tool == "search_by_title" and x.data.status == "found"
    ]
    details = [
        x
        for x in out.tool_results
        if x.tool == "get_report_detail" and x.data.status == "found"
    ]
    # 선행 제목 검색과 후속 상세 조회 중 하나라도 성공 결과가 없으면 연쇄 작업 미성립 처리
    require(bool(titles) and bool(details), "missing_dependency")
    # TODO D32-A05-01: 선행 검색 첫 ID를 추출하세요.

    # 첫 번째 제목 검색 결과의 최상단(report_id 오름차순 첫 행) ID를 기준 대상으로 확정
    first_id = titles[0].data.rows[0].report_id
    # TODO D32-A05-03: 반복 검색 대상 변경을 검사하세요.

    # 반복 검색 과정에서 기준 대상 ID가 달라지는 비결정적 동작이나 대상 변경을 차단
    require(all(x.data.rows[0].report_id == first_id for x in titles), "changed_target")
    # TODO D32-A05-02: 후속 상세 조회의 ID를 대조하세요.

    # 모든 후속 상세 조회가 선행 검색에서 확보한 first_id를 정확히 조회했는지 대조
    require(all(x.data.report_id == first_id for x in details), "wrong_detail_id")
    # tool_trace 내 호출 순서 인덱스를 매핑해 선후 실행 순서 검증 준비
    positions = {t.tool_call_id: i for i, t in enumerate(out.tool_trace)}
    # TODO D32-A05-04: 응답 Trace에서 선행 결과 순서를 검사하세요. 서버는 Model 라운드도 별도로 검사합니다.

    # 응답 Trace에서 첫 제목 검색이 모든 상세 조회보다 먼저 기록됐는지 순서 무결성 확인
    require(
        positions[titles[0].tool_call_id]
        < min(positions[d.tool_call_id] for d in details),
        "trace_order",
    )
    return first_id


def execution_budget(meter, settings):
    """
    에이전트 1회 실행에 소모된 도구·모델 호출 수와 지연 시간 계약을 검증.
    설정된 상한(budget)을 초과한 과다 호출이나 계측 누락을 사후 탐지하기 위함.
    """
    summary = meter.summary()
    # TODO D32-A06-01: Tool 호출 예약 수와 상한을 비교하세요.

    # 도구 호출 예약 수가 정책 상한(max_tool_calls) 이내인지 확인해 도구 남용 방지
    require(summary["tool_calls"] <= settings.max_tool_calls, "tool_budget")
    # TODO D32-A06-02: Model 호출 예약 수와 상한을 비교하세요.

    # 모델 호출 예약 수가 정책 상한(max_model_calls) 이내인지 확인해 무한 루프·과금 방지
    require(summary["model_calls"] <= settings.max_model_calls, "model_budget")
    # TODO D32-A06-03: 사용량 보고 수와 Model 예약 수를 비교하세요.

    # 관측된 사용량 보고 횟수가 실제 모델 호출 예약 수를 초과하는 계측 불일치 차단
    require(summary["usage_observed_calls"] <= summary["model_calls"], "usage_contract")
    # TODO D32-A06-04: 경과 시간의 유효성을 검사하세요.

    # 경과 시간(latency_ms)이 음수로 기록되는 타이머 이상 여부 확인
    require(summary["latency_ms"] >= 0, "latency_contract")
    return summary


def verify_answer(raw, required, rid=None):
    """
    에이전트의 원시 응답을 파싱한 뒤 완료 상태, 도구 이력, 출처 인용, SQL 결과 정합성을 종합 검증.
    HTTP 200 응답이라도 내부 업무 미완료, 불필요한 도구 호출, 근거 없는 인용(환각),
    Trace·SQL 결과 불일치가 숨어 있지 않도록 다층 검증을 수행하기 위함.
    """
    out = AskResponse.model_validate(raw)
    # TODO D32-A08-01: HTTP 200과 별도로 업무 완료 상태를 검사하세요.

    # 전송 성공(HTTP 200)과 별개로 업무 자체가 completed 상태에 도달했는지 확인
    require(out.status == "completed", "not_completed")
    # 실제 성공('found')으로 끝난 도구 집합과 검증 플래그를 함께 확인해 필수 도구 누락 차단
    found = {x.tool for x in out.tool_trace if x.status == "found"}
    # TODO D32-A08-02: 필요한 Tool 실행을 검사하세요.
    require(
        required <= found and out.validation.required_tools_observed, "required_tools"
    )
    # 요청된 업무에 불필요한 도구를 모델이 임의로 호출했는지 여부 검사
    require({x.tool for x in out.tool_trace} <= required, "unexpected_tool")
    # 답변 본문의 [RPT-번호] 인용과 sources 목록의 source_id가 정확히 대응하는지 확인
    ids = [x.source_id for x in out.sources]
    require(
        citation_ids(
            ModelAnswer(status=out.status, answer=out.answer, source_ids=ids), set(ids)
        ),
        "citation",
    )
    # source_id 문자열 형식이 내부 report_id와 일치('RPT-{report_id}')하는지 식별자 무결성 검증
    require(
        all(x.source_id == f"RPT-{x.report_id}" for x in out.sources), "source_identity"
    )
    # RAG 검색이 포함된 요청이면 기대 보고서 ID(rid)가 인용됐는지 확인하고, SQL 전용이면 sources 비움을 강제
    if "rag_search" in required:
        # TODO D32-A08-03: 실제 인용 보고서 ID를 검사하세요.

        require({x.report_id for x in out.sources} == {rid}, "source_id")
    else:
        require(not out.sources, "sql_sources")
    calls = {x.tool_call_id: (x.tool, x.status) for x in out.tool_trace}
    # TODO D32-A08-04: Tool Call ID 중복 여부를 검사하세요.

    # 동일 tool_call_id가 Trace에 중복 기록되는 이상 현상 탐지용 자리(과제 구현 전까지 __todo__ 마커 유지)
    require(__todo__("UNIMPLEMENTED_D32-A08-04"), "duplicate_trace")
    # rag_search를 제외한 모든 SQL 도구 Trace ID가 tool_results에 빠짐없이 대응하는지 커버리지 확인
    require(
        {x.tool_call_id for x in out.tool_results}
        == {t.tool_call_id for t in out.tool_trace if t.tool != "rag_search"},
        "sql_trace_coverage",
    )
    # 서버 측 검증기가 판정한 컨텍스트-인용 일치 플래그가 참인지 재확인
    require(out.validation.citations_match_context, "citation_flag")
    # SQL 도구 결과 목록에 동일 tool_call_id가 중복 적재되지 않았는지 유일성 검사
    require(
        len({x.tool_call_id for x in out.tool_results}) == len(out.tool_results),
        "duplicate_sql_result",
    )
    # 각 SQL 결과 항목의 도구명·상태가 tool_trace 기록과 1:1로 일치하는지 교차 검증
    for item in out.tool_results:
        require(
            calls.get(item.tool_call_id) == (item.tool, item.data.status), "sql_trace"
        )
    # 제목 검색 후 상세 조회를 요구하는 복합 업무일 때만 연쇄 실행 순서·ID 일치 검증 수행
    if required == {"search_by_title", "get_report_detail"}:
        sequential(out)
    return out


"""
전체 구조 평가 및 설계 의도 요약.
1. 다층 사후 검증 : 실행 예산(execution_budget), 연쇄 도구 정합성(sequential), 최종 응답·인용·SQL 추적(verify_answer)으로 책임을 분리해 실패 원인을 즉시 특정할 수 있는 구조.
2. 환각·계약 위반 차단 : RAG/SQL 분기별 출처 규칙, citation_ids 대조, tool_trace와 tool_results의 1:1 교차 검증을 통해 모델의 거짓 인용과 도구 계약 이탈을 엄격히 탐지.
3. 결정적 순서 검증 : 제목 검색 첫 ID 고정과 Trace 인덱스 비교를 통해 다단계 에이전트 워크플로의 재현성과 신뢰성을 보장하는 설계.
"""
