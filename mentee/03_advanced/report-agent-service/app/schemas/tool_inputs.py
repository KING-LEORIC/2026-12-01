"""모델에 노출되는 업무 인수와 서버가 주입하는 호출 ID를 분리한다."""

# 학습용 과제 추적 마커 도구를 사용하기 위해 가져옴
# - todo (별칭 __todo__) : 과제 진행 상태 표시 및 스캐폴딩 유지를 위한 내부 마커
from tools.todo import todo as __todo__

# 타입 힌트에 런타임 검증 메타데이터를 결합하기 위해 가져옴
# - Annotated : 기본 자료형에 Pydantic 제약 조건을 부착해 스키마와 검증 규칙을 함께 정의하기 위함
from typing import Annotated

# 모델에 노출되는 입력값의 타입 엄격성과 길이·범위 제약을 강제하기 위해 가져옴
# - Field : 정수 범위(ge, le) 등 필드별 세부 검증 규칙과 기본값 메타데이터를 지정하기 위함
# - StrictInt : 문자열이나 불리언의 암묵적 정수 변환을 차단하고 순수 정수만 허용하기 위함
# - StringConstraints : 문자열 앞뒤 공백 제거, 최소/최대 길이, 엄격한 문자열 타입 검증을 적용하기 위함
from pydantic import Field, StrictInt, StringConstraints

# 에이전트 도구 스키마의 공통 기반 계약과 도메인별 검증 타입을 재사용하기 위해 가져옴
# - Contract : 모델에 노출되는 입력 스키마의 공통 직렬화 및 검증 규약을 제공하는 기반 클래스
# - Category : 허용된 보고서 카테고리 코드만 통과시키도록 제한하는 도메인 타입
# - Query : RAG 검색 질의문의 형식과 길이를 검증하는 도메인 타입
# - ReportId : 보고서 식별자의 유효한 형식만 허용해 잘못된 조회 요청을 방지하는 도메인 타입
# - K : RAG 검색 시 반환할 상위 문서 개수(Top-K)의 허용 범위를 제한하는 도메인 타입
from app.schemas.agent import Contract, Category, Query, ReportId, K

"""에이전트 도구 호출 시 모델에 노출되는 업무용 입력 스키마 정의 모듈.
LLM이 생성하는 검색·조회 인수(질의어, 키워드, 보고서 ID, 카테고리, 건수 제한)의
타입과 허용 범위를 엄격히 제한해 비정상 입력이나 과도한 조회 비용을 사전에 차단하고,
서버가 내부적으로 주입하는 호출 ID와 업무 인수를 명확히 분리하는 구조.
"""

# 빈 공백 문자열이나 과도하게 긴 검색어가 DB/검색 엔진으로 전달되는 것을 방지하기 위한 제목 검색어 타입
# 앞뒤 공백 자동 제거 후 1~100자 이내의 순수 문자열만 허용
Keyword = Annotated[str, StringConstraints(strict=True, strip_whitespace=True,
                                          # TODO D32-A02-04: 검색어 최대 길이를 지정하세요.
                                          min_length=1, max_length=100))]

class RagInput(Contract):
    """벡터 기반 RAG 문서 검색 도구의 입력 스키마.
    검색 질의문과 선택적 카테고리 필터, 반환 문서 개수(k)를 제한해
    불필요한 대량 컨텍스트 조회와 토큰 낭비를 방지하기 위한 계약.
    """

    query: Query
    # 특정 카테고리로 검색 대상을 좁힐 때만 사용하며, 미지정 시 전체 카테고리 대상 검색
    category_code: Category | None = None
    # 검색 결과 과다 반환으로 인한 응답 지연 및 비용 증가를 막기 위해 기본값을 3건으로 제한
    k: K = 3

class LookupInput(Contract):
    """특정 보고서의 처리 상태 조회 도구의 입력 스키마.
    검증된 ReportId 타입만 허용해 임의 문자열 주입으로 인한 조회 오류를 방지하기 위함.
    """
    report_id: ReportId

class TitleSearchInput(Contract):
    """보고서 제목 키워드 검색 도구의 입력 스키마.
    검색어 길이와 최대 조회 건수를 함께 제한해 풀스캔 부하 및 과다 결과 반환을 차단하는 구조.
    """
    # TODO D32-A02-01: 제목 검색어의 제한 타입을 지정하세요.
    keyword: Keyword
    category_code: Category | None = None
    # TODO D32-A02-03: 제목 조회 최대 건수를 제한하세요.
    # 한 번의 제목 조회로 1~5건까지만 반환하도록 상한을 두어 과도한 결과 노출 및 토큰 소모 방지
    limit: Annotated[StrictInt, Field(ge=1, le=5)] = 5

class DetailInput(Contract):
    """단일 보고서 상세 내용 조회 도구의 입력 스키마.
    상세 본문 조회 전 유효한 보고서 ID 형식인지 선검증해 잘못된 리소스 접근을 차단하기 위함.
    """
    # TODO D32-A02-02: 상세 조회 ID 타입을 지정하세요.
    report_id: ReportId

class CountInput(Contract):
    """카테고리별 보고서 건수 집계 도구의 입력 스키마.
    특정 카테고리 단건 집계 또는 전체 집계를 분기하기 위해 선택적 필터만 노출하는 구조.
    """

    # 카테고리 미지정(None) 시 전체 보고서 대상 집계로 동작
    category_code: Category | None = None


# 도구 이름과 입력 검증 스키마 클래스를 1:1로 매핑한 레지스트리
# 도구 실행 전 해당 스키마로 인수를 사전 검증하고, 모델에 노출할 JSON 스키마를 자동 생성하기 위함
INPUTS = {'rag_search': RagInput, 'lookup_status': LookupInput,
          'search_by_title': TitleSearchInput, 'get_report_detail': DetailInput,
          'count_reports_by_category': CountInput}

"""전체 구조 평가 및 설계 의도 요약.
1. 관심사 분리 : 모델이 채워야 하는 업무 인수와 서버가 주입하는 호출 ID를 분리해 스키마 오염과 ID 스푸핑 위험을 낮춘 구조.
2. 엄격한 타입 검증 : StrictInt, StringConstraints, 도메인 전용 타입(Query, ReportId, Category, K)을 조합해 암묵적 형변환과 비정상 입력을 실행 전 단계에서 차단.
3. 비용·부하 방어 : k=3 기본값, limit 1~5 제한, 키워드 최대 100자 제한을 통해 검색 부하와 컨텍스트 토큰 낭비를 예방하는 방어적 설계.
4. 중앙 매핑 관리 : INPUTS 딕셔너리로 도구명과 스키마를 일원화해 도구 추가·변경 시 검증 누락을 방지하는 유지보수 친화적 구성.
"""