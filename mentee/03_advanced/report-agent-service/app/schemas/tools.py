"""LangChain SDK 어댑터: Tool Call ID는 모델 인수에 포함하지 않는다."""

# 타입 힌트에 런타임 주입 메타데이터를 결합하기 위해 가져옴
# - Annotated : 문자열 타입에 LangChain의 InjectedToolCallId 마커를 부착해 런타임 전용 인수로 지정하기 위함
from typing import Annotated

# LLM 스키마에서 특정 필드를 숨기고 실행 시점에만 값을 주입하기 위해 가져옴
# - InjectedToolCallId : 모델이 생성하는 JSON 스키마에서 tool_call_id를 제외하고 LangChain 런타임이 직접 채우도록 하는 마커
from langchain_core.tools import InjectedToolCallId

# 모델용 순수 업무 입력 스키마와 공통 제약 타입을 상속·재사용하기 위해 가져옴
# - RagInput : RAG 검색 도구의 업무 입력 스키마 기반 클래스
# - LookupInput : 보고서 상태 조회 도구의 업무 입력 스키마 기반 클래스
# - TitleSearchInput : 제목 키워드 검색 도구의 업무 입력 스키마 기반 클래스
# - DetailInput : 보고서 상세 조회 도구의 업무 입력 스키마 기반 클래스
# - CountInput : 카테고리별 건수 집계 도구의 업무 입력 스키마 기반 클래스
# - Keyword : 제목 검색어 길이·공백 제약 타입 재노출 및 참조용 심볼
# - INPUTS : 도구명과 기본 입력 스키마 매핑 레지스트리 참조용 심볼
from app.schemas.tool_inputs import (
    INPUTS,
    CountInput,
    DetailInput,
    Keyword,
    LookupInput,
    RagInput,
    TitleSearchInput,
)

"""LangChain SDK 전용 도구 입력 어댑터 스키마 모듈.

순수 업무 인수만 정의된 기반 스키마(app.schemas.tool_inputs)를 상속한 뒤
InjectedToolCallId가 적용된 tool_call_id 필드를 확장해,
모델에는 호출 ID를 노출하지 않으면서 서버 런타임에서는 안전하게 추적 ID를 주입받는 구조.
"""


class RagToolInput(RagInput):
    """LangChain용 RAG 검색 도구 입력 어댑터.

    모델의 검색 질의 인수에 런타임 전용 호출 ID를 결합해 실행 추적을 지원하기 위함.
    """

    # LLM 인수 스키마에서 제외해 모델의 ID 임의 생성 및 스푸핑을 방지하고 서버 런타임만 주입
    tool_call_id: Annotated[str, InjectedToolCallId]


class LookupToolInput(LookupInput):
    """LangChain용 보고서 상태 조회 도구 입력 어댑터.

    상태 조회 업무 스키마를 유지하면서 LangChain 도구 호출 식별자를 안전하게 전달하기 위함.
    """

    # 모델에 노출하지 않고 실행 컨텍스트의 실제 tool_call_id를 자동 바인딩
    tool_call_id: Annotated[str, InjectedToolCallId]


class TitleToolInput(TitleSearchInput):
    """LangChain용 제목 키워드 검색 도구 입력 어댑터.

    제목 검색 제약(Keyword, limit)은 그대로 계승하고 호출 ID만 런타임 주입으로 분리하기 위함.
    """

    # 모델의 도구 호출 스키마 오염을 막기 위해 서버 측에서만 주입되는 추적 식별자
    tool_call_id: Annotated[str, InjectedToolCallId]


class DetailToolInput(DetailInput):
    """LangChain용 보고서 상세 조회 도구 입력 어댑터.

    단일 보고서 조회 인수와 런타임 호출 ID의 책임을 분리해 결합도를 낮추는 구조.
    """

    # LLM이 직접 값을 채우지 못하도록 차단하고 프레임워크가 실행 시점에 주입
    tool_call_id: Annotated[str, InjectedToolCallId]


class CountToolInput(CountInput):
    """LangChain용 카테고리별 건수 집계 도구 입력 어댑터.

    집계 필터 스키마에 LangChain 실행 추적용 호출 ID를 비침투적으로 추가하기 위함.
    """

    # 모델 스키마 비공개 처리로 불필요한 토큰 생성 및 잘못된 ID 전달 방지
    tool_call_id: Annotated[str, InjectedToolCallId]


"""전체 구조 평가 및 설계 의도 요약.

1. 계층 분리 및 재사용 : 순수 도메인 스키마(tool_inputs)와 프레임워크 종속 어댑터(InjectedToolCallId)를 상속으로 분리해 LangChain 교체·업그레이드 시 도메인 검증 로직의 변경을 최소화한 구조.
2. 보안 및 스푸핑 방지 : tool_call_id를 모델 JSON 스키마에서 완전히 은닉하고 런타임 주입만 허용해 LLM의 호출 ID 변조 및 환각 입력을 차단.
3. 일관된 어댑터 패턴 : 5개 도구 입력 클래스 모두 동일한 방식으로 확장해 도구 실행 파이프라인 전반에서 일관된 추적·로깅 인터페이스를 보장하는 설계.
"""
