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

# 보고서 식별자의 유효성 검증 타입을 일관되게 적용하기 위해 가져옴
# - ReportId : 유효한 보고서 ID 형식만 허용해 잘못된 상세 조회 요청을 사전에 차단하는 도메인 타입
from app.schemas.agent import ReportId

# 상세 조회 도구의 LangChain 어댑터 입력 스키마를 연결하기 위해 가져옴
# - DetailToolInput : report_id 검증과 런타임 tool_call_id 주입을 함께 처리하는 도구 입력 스키마
from app.schemas.tools import DetailToolInput

# SQL 기반 도구의 공통 실행, 권한 검증, 계측, 오류 처리를 재사용하기 위해 가져옴
# - execute_sql_tool : 인자 검증, 스코프 확인, 미터링, 예외 마스킹을 일괄 수행하는 공통 실행 래퍼
from app.tools.sql_common import execute_sql_tool

"""단일 보고서 상세 정보 및 본문 미리보기 SQL 조회 도구 팩토리 모듈.
저장소(repo), 접근 범위(scope), 계측기(meter)를 클로저로 바인딩해
에이전트가 특정 보고서 ID의 원문 preview(최대 3000자)를 안전하게 조회하도록 구성하고,
공통 SQL 실행 래퍼로 권한 검증과 예외 처리를 일원화하는 구조.
"""


def make_report_detail_tool(repo, scope, meter):
    """런타임 의존성(repo, scope, meter)을 주입한 보고서 상세 조회 도구 생성 팩토리.
    인프라 객체를 클로저로 은닉해 모델의 직접 접근을 차단하고,
    상세 본문 조회 시 일관된 권한·오류 처리 정책을 적용하기 위함.
    """

    # 모델에 노출할 인수 구조를 DetailToolInput으로 고정해 ID 형식 검증과 호출 ID 은닉을 동시에 적용
    @tool(args_schema=DetailToolInput)
    def get_report_detail(
        report_id: ReportId, tool_call_id: Annotated[str, InjectedToolCallId]
    ) -> str:
        """보고서 ID 기반 상세 정보 및 본문 preview(최대 3000자) 조회 도구.
        사용자가 지정했거나 제목 검색으로 확인한 단건 보고서의 원문 일부를 확인하는 용도이며,
        요약 생성이나 의미 검색 도구와 역할을 분리하기 위함.
        """

        # 공통 SQL 실행기로 스코프 검증과 계측을 위임하고, 상세 조회 콜백으로 report_id와 권한 필터(cat) 전달
        return execute_sql_tool(
            "get_report_detail",
            {"report_id": report_id},
            tool_call_id,
            # TODO D32-A03-02: 상세 조회 ID를 전달하세요.
            scope,
            meter,
            lambda a, cat: repo.get_report_detail(a["report_id"], cat),
        )

    # 도구 실행 중 예외 발생 시 에이전트 루프 중단을 막고 복구 가능한 오류 메시지로 전환
    get_report_detail.handle_tool_error = True
    # 입력 검증 실패 시 내부 상세 트레이스 노출을 차단하고 표준화된 오류 키만 반환
    get_report_detail.handle_validation_error = "invalid_input"
    return get_report_detail


"""전체 구조 평가 및 설계 의도 요약.
1. 의존성 은닉 및 보안 : repo, scope, meter를 팩토리 클로저에 가두고 tool_call_id를 InjectedToolCallId로 분리해 모델의 권한·ID 변조를 차단한 구조.
2. 역할 명확화 : 본문 최대 3000자 preview 조회 전용임을 명시해 과도한 컨텍스트 토큰 적재를 방지하고 요약 도구와의 혼동을 예방.
3. 회복 탄력성 : handle_tool_error와 handle_validation_error 설정으로 비정상 입력이나 DB 오류 시에도 에이전트가 안전하게 대처할 수 있는 설계.
"""
