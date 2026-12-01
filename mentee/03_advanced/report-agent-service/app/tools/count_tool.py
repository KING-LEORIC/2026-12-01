# 타입 힌트에 런타임 주입 메타데이터를 결합하기 위해 가져옴
# - Annotated : tool_call_id에 InjectedToolCallId 마커를 부착해 모델 스키마에서 제외하기 위함
from typing import Annotated

# 일반 파이썬 함수를 에이전트가 호출 가능한 LangChain 도구 객체로 변환하기 위해 가져옴
# - tool : 함수 시그니처와 args_schema를 기반으로 도구 메타데이터와 실행 인터페이스를 생성하는 데코레이터
from langchain.tools import tool

# LLM 스키마에서 호출 ID를 숨기고 실행 시점에만 값을 주입하기 위해 가져옴
# - InjectedToolCallId : 모델의 JSON 스키마에는 노출하지 않고 런타임이 tool_call_id를 자동 채우도록 하는 마커
from langchain_core.tools import InjectedToolCallId

# 미구현 과제 추적 마커 도구의 일관된 참조를 유지하기 위해 가져옴
# - todo (별칭 __todo__) : 과제 진행 상태 표시 및 스캐폴딩 유지를 위한 내부 마커
from tools.todo import todo as __todo__

# 허용된 보고서 카테고리 코드만 필터로 받도록 제한하기 위해 가져옴
# - Category : 정의된 API Category 범위 외의 임의 문자열 입력을 차단하는 도메인 타입
from app.schemas.agent import Category

# 카테고리 집계 도구의 LangChain 어댑터 입력 스키마를 연결하기 위해 가져옴
# - CountToolInput : 선택적 카테고리 필터 검증과 런타임 tool_call_id 주입을 함께 처리하는 입력 스키마
from app.schemas.tools import CountToolInput

# SQL 기반 도구의 공통 실행, 권한 검증, 계측, 오류 처리를 재사용하기 위해 가져옴
# - execute_sql_tool : 인자 검증, 스코프 확인, 미터링, 예외 마스킹을 일괄 수행하는 공통 실행 래퍼
from app.tools.sql_common import execute_sql_tool

"""등록 보고서의 카테고리별 건수 SQL 집계 도구 팩토리 모듈.
저장소(repo), 접근 범위(scope), 계측기(meter)를 클로저로 바인딩해
벡터 임베딩 수가 아닌 실제 등록 보고서 기준의 카테고리별 통계를 반환하고,
0건인 카테고리까지 누락 없이 집계하도록 구성한 구조.
"""


def make_category_count_tool(repo, scope, meter):
    """런타임 의존성(repo, scope, meter)을 주입한 카테고리 건수 집계 도구 생성 팩토리.
    집계 실행 전 접근 범위(scope)와 API Category 유효성을 강제해
    허용되지 않은 카테고리 조회나 통계 왜곡을 방지하기 위함.
    """

    # 모델에 노출할 인수 구조를 CountToolInput으로 고정해 선택적 필터 검증과 호출 ID 은닉을 적용
    @tool(args_schema=CountToolInput)
    def count_reports_by_category(
        tool_call_id: Annotated[str, InjectedToolCallId],
        category_code: Category | None = None,
    ) -> str:
        """등록 보고서의 Category별 건수 집계 도구.
        0건인 카테고리도 포함해 API Category 기준 등록 건수를 반환하며,
        벡터 인덱스 수(eligible_vectors)와 혼동되지 않도록 역할을 분리하기 위함.
        """

        # 공통 SQL 실행기가 스코프·입력 검증 후 넘겨주는 최종 카테고리(cat)를 집계 저장소에 전달
        return execute_sql_tool(
            "count_reports_by_category",
            {"category_code": category_code},
            tool_call_id,
            scope,
            meter,
            # TODO D32-A03-03: API Category를 집계 함수에 전달하세요.
            lambda a, cat: repo.count_reports_by_category(cat),
        )

    # 집계 쿼리 실행 오류 시 에이전트 중단 없이 오류 응답으로 안전하게 복구하도록 설정
    count_reports_by_category.handle_tool_error = True
    # 스키마 검증 실패 시 내부 구현 노출을 막고 표준 오류 코드('invalid_input')만 반환
    count_reports_by_category.handle_validation_error = "invalid_input"
    return count_reports_by_category


"""전체 구조 평가 및 설계 의도 요약.
1. 통계 정합성 보장 : 벡터 임베딩 수가 아닌 등록 보고서 테이블 기준 집계를 수행하고 0건 카테고리까지 포함해 현황 파악의 누락을 방지한 구조.
2. 권한·입력 일원화 : execute_sql_tool이 해석한 최종 카테고리 필터(cat)를 그대로 repo에 전달해 접근 범위 정책과 도구 동작을 일치시킴.
3. 안전한 실패 처리 : handle_tool_error와 handle_validation_error 설정으로 잘못된 카테고리 요청 시에도 에이전트 루프 안정성을 유지하는 설계.
"""
