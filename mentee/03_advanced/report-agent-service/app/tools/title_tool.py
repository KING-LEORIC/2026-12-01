# 미구현 과제 지점을 명시적으로 표시하기 위해 가져옴
# - todo (별칭 __todo__) : 미구현 인자(조회 상한 전달 등) 위치를 실행 시점에 식별하기 위한 과제용 마커
# 타입 힌트에 런타임 주입 메타데이터를 결합하기 위해 가져옴
# - Annotated : tool_call_id에 InjectedToolCallId 마커를 부착해 모델 스키마에서 제외하기 위함
from typing import Annotated

# 일반 파이썬 함수를 에이전트가 호출 가능한 LangChain 도구 객체로 변환하기 위해 가져옴
# - tool : 함수 시그니처와 args_schema를 기반으로 도구 메타데이터와 실행 인터페이스를 생성하는 데코레이터
from langchain.tools import tool

# LLM 스키마에서 호출 ID를 숨기고 실행 시점에만 값을 주입하기 위해 가져옴
# - InjectedToolCallId : 모델의 JSON 스키마에는 노출하지 않고 런타임이 tool_call_id를 자동 채우도록 하는 마커
from langchain_core.tools import InjectedToolCallId
from tools.todo import todo as __todo__

# 도메인 허용 카테고리 및 결과 건수 제한 타입을 일관되게 적용하기 위해 가져옴
# - Category : 허용된 보고서 카테고리 코드만 필터로 받도록 제한하는 도메인 타입
# - K : 반환 건수(limit)의 허용 범위를 제한하는 도메인 타입
from app.schemas.agent import Category, K

# 제목 검색 전용 검증 제약과 LangChain 어댑터 입력 스키마를 연결하기 위해 가져옴
# - Keyword : 공백 제거 및 길이(1~100자)가 제한된 제목 검색어 타입
# - TitleToolInput : 모델 입력 검증과 런타임 tool_call_id 주입을 함께 처리하는 도구 입력 스키마
from app.schemas.tools import Keyword, TitleToolInput

# SQL 기반 도구의 공통 실행, 권한 검증, 계측, 오류 처리를 재사용하기 위해 가져옴
# - execute_sql_tool : 인자 검증, 스코프 확인, 미터링, 예외 마스킹을 일괄 수행하는 공통 실행 래퍼
from app.tools.sql_common import execute_sql_tool

"""제목 키워드 기반 보고서 SQL 검색 도구 팩토리 모듈.
저장소(repo), 접근 범위(scope), 계측기(meter)를 클로저로 바인딩해
에이전트 실행 컨텍스트에 맞는 제목 검색 도구를 생성하고,
공통 SQL 실행 래퍼를 통해 권한·검증·예외 처리를 표준화하는 구조.
"""


def make_title_search_tool(repo, scope, meter):
    """런타임 의존성(repo, scope, meter)을 주입한 제목 검색 도구 생성 팩토리.
    외부 의존성을 도구 인자에서 분리해 모델에 노출되지 않도록 은닉하고,
    에러 발생 시 에이전트 루프가 중단되지 않도록 안전한 오류 핸들러를 설정하기 위함.
    """

    # 모델에 노출할 인수 구조를 TitleToolInput으로 고정해 입력 검증과 호출 ID 은닉을 동시에 적용
    @tool(args_schema=TitleToolInput)
    def search_by_title(
        keyword: Keyword,
        tool_call_id: Annotated[str, InjectedToolCallId],
        category_code: Category | None = None,
        limit: K = 5,
    ) -> str:
        """사용자가 명시한 제목 포함 문자열 기반 보고서 SQL 검색 도구.
        최대 5건을 report_id 오름차순으로 조회하는 정확 매칭 용도이며,
        의미 기반 RAG 검색이나 본문 요약 용도와 역할을 분리하기 위함.
        """

        # 공통 SQL 실행기로 검증·권한·계측을 위임하고, 실제 DB 조회 로직만 콜백으로 전달
        # 조회 상한 인자 위치는 과제 구현 전까지 __todo__ 마커로 미구현 상태 표시
        return execute_sql_tool(
            "search_by_title",
            {"keyword": keyword, "category_code": category_code, "limit": limit},
            tool_call_id,
            scope,
            meter,
            lambda a, cat: repo.search_by_title(
                a["keyword"], cat, __todo__("UNIMPLEMENTED_D32-A03-01")
            ),
        )

    # 도구 실행 중 예외가 발생해도 에이전트 전체가 크래시되지 않고 오류 메시지를 모델에 반환하도록 설정
    search_by_title.handle_tool_error = True
    # 스키마 검증 실패 시 내부 스택트레이스 노출을 막고 표준화된 오류 키('invalid_input')만 반환
    search_by_title.handle_validation_error = "invalid_input"
    return search_by_title


"""전체 구조 평가 및 설계 의도 요약.
1. 의존성 은닉(클로저 팩토리) : repo, scope, meter를 팩토리 함수로 캡슐화해 모델이 인프라 객체에 접근하거나 변조할 수 없도록 차단한 구조.
2. 횡단 관심사 분리 : SQL 실행 전후의 스코프 검증, 계측(meter), 에러 처리를 execute_sql_tool에 위임해 도구 함수 자체를 간결하게 유지.
3. 안전한 실패 처리 : handle_tool_error와 handle_validation_error 설정으로 잘못된 입력이나 런타임 오류 시 내부 상세 정보 유출 없이 에이전트 복구 유도.
"""
