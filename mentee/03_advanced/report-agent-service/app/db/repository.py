"""B-03/B-05/B-10: 고정 SELECT와 bind parameter만 사용. SQL을 모델에 노출하지 않는다."""

# 고정 SQL 문장을 안전하게 컴파일하고 바인드 파라미터를 바인딩하기 위해 가져옴
# - text : 문자열 결합 대신 :param 형식의 바인드 파라미터를 사용해 SQL 인젝션을 방지하는 SQLAlchemy 구문 래퍼
from sqlalchemy import text

# 미구현 과제 추적 마커 도구의 일관된 참조를 유지하기 위해 가져옴
# - todo (별칭 __todo__) : 과제 진행 상태 표시 및 스캐폴딩 유지를 위한 내부 마커
from tools.todo import todo as __todo__

# 현재 활성화된 임베딩 모델명을 조회 조건에 일관되게 반영하기 위해 가져옴
# - MODEL : 인덱스 신선도(FRESH) 검사 및 벡터 검색 시 모델 불일치를 방지하기 위한 전역 설정 상수
from app.core.settings import MODEL

# DB 상태 불량 시 내부 예외 대신 도메인 표준 에러로 변환하기 위해 가져옴
# - ServiceError : 사전 점검 실패 시 인프라 세부 정보를 감추고 'DB_UNAVAILABLE' 상태만 전파하기 위한 예외 클래스
from app.services.errors import ServiceError

"""PostgreSQL + pgvector 기반 보고서 읽기 전용 저장소 모듈.
고정 SELECT 템플릿과 바인드 파라미터만 허용해 모델로 인한 임의 SQL 실행 및 노출을 차단하고,
임베딩 신선도 검증, 하이브리드/벡터 후보 추출, 제목·상세·카테고리 집계 및
무결성 스냅샷 기능을 일관된 읽기 트랜잭션으로 제공하는 구조.
"""

# 시스템이 허용하는 공식 보고서 카테고리 코드 집합; preflight 시 DB 마스터 테이블과 일치 여부를 검증하기 위함
CATEGORIES = {
    "EXPERIMENT",
    "DAILY_WORK",
    "RESEARCH_PLAN",
    "DATA_PROCESSING",
    "PROMPT",
    "MEETING",
}
# PostgreSQL 내장 sha256(bytea): 기존 UTF-8 SHA-256과 동일. 신규 extension 불필요.
# 인덱싱 완료 상태, 현재 모델 일치, 384차원 정규화 벡터, 본문 overview SHA-256 해시 일치를 모두 확인하는 공통 WHERE 절
# PostgreSQL 내장 sha256(bytea) 함수를 사용해 별도 확장 없이 UTF-8 해시 무결성을 검증하기 위함
FRESH = """r.index_status = 'ready' AND e.model_name = :model
AND e.indexed_revision = r.revision AND public.vector_dims(e.embedding) = 384
AND public.vector_norm(e.embedding) > 0
AND e.overview_hash = encode(sha256(convert_to(r.overview,'UTF8')),'hex')"""
# 보고서 메타(reports), 임베딩(report_embeddings), 읽기 뷰(report_read_view)를 결합하는 공통 JOIN 절
JOIN = """FROM public.reports r JOIN public.report_embeddings e ON e.report_id=r.report_id
JOIN public.report_read_view v ON v.report_id=r.report_id"""
# 스냅샷 무결성 검증 시 순회할 고정 테이블 목록; 동적 테이블명 주입 위험을 원천 차단하기 위함
TABLES = (
    "report_categories",
    "reports",
    "report_embeddings",
    "experiment_reports",
    "daily_work_reports",
    "research_plans",
    "data_processing_reports",
    "prompt_reports",
    "prompt_versions",
    "meeting_minutes",
)


class Repository:
    """보고서 메타데이터·본문·벡터 검색을 담당하는 읽기 전용 데이터 접근 계층.
    모든 쿼리를 읽기 전용 컨텍스트(db.read)와 바인드 파라미터로 제한해
    데이터 변조 및 SQL 인젝션을 방지하기 위함.
    """

    def __init__(self, db):
        """데이터베이스 커넥션 매니저를 주입받아 저장소 인스턴스를 초기화."""
        self.db = db

    def preflight(self):
        """서비스 기동 전 DB 환경, pgvector 확장, 카테고리 마스터 및 유효 벡터 수를 검증.
        비정상 DB나 스키마 불일치 상태에서 요청을 처리하다 런타임 장애가 나는 것을 사전에 차단하기 위함.
        """
        with self.db.read() as conn:
            db = conn.execute(text("SELECT current_database()")).scalar_one()
            extension = conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname='vector'")
            ).scalar_one_or_none()
            codes = set(
                conn.execute(
                    text("SELECT code FROM public.report_categories")
                ).scalars()
            )
            # 대상 DB명, pgvector 확장 설치 여부, 카테고리 코드 집합 중 하나라도 어긋나면 즉시 서비스 불가 처리
            if db != "report_agent_lab" or not extension or codes != CATEGORIES:
                raise ServiceError("DB_UNAVAILABLE")
            count = conn.execute(
                text("SELECT count(*) " + JOIN + " WHERE " + FRESH), {"model": MODEL}
            ).scalar_one()
            return {
                "db": "ready",
                "database": db,
                "pgvector": extension,
                "categories": sorted(codes),
                "eligible_vectors": count,
            }

    def candidates(self, vector, category_code, top_k, report_id=None):
        """pgvector 코사인 거리(<=>) 기준으로 신선도가 검증된 상위 K개 후보 보고서를 조회.
        원문과 벡터를 단일 SELECT 스냅샷에서 함께 읽어 데이터 불일치를 방지하기 위함.
        """

        # 실제 pgvector cosine distance(<=>) 오름차순; 원문과 벡터를 같은 SELECT snapshot에서 조회.
        # 동점 거리 발생 시 결정적 정렬을 보장하기 위해 report_id 오름차순을 보조 정렬 키로 사용
        sql = text(
            """SELECT v.report_id,v.title,v.content,v.overview,v.category_code,v.revision,
            e.embedding OPERATOR(public.<=>) CAST(:vec AS public.vector) AS distance
            """
            + JOIN
            + " WHERE "
            + FRESH
            + """
            AND (CAST(:cat AS text) IS NULL OR v.category_code=:cat)
            AND (CAST(:rid AS bigint) IS NULL OR v.report_id=:rid)
            ORDER BY distance ASC, v.report_id ASC LIMIT :k"""
        )
        # 입력 벡터를 PostgreSQL vector 캐스팅 문자열 포맷('[x1,x2,...]')으로 직렬화
        params = {
            "vec": "[" + ",".join(str(float(x)) for x in vector) + "]",
            "model": MODEL,
            "cat": category_code,
            "rid": report_id,
            "k": top_k,
        }
        with self.db.read() as conn:
            return [dict(row) for row in conn.execute(sql, params).mappings()]

    def lookup(self, report_id, category=None):
        """특정 보고서의 인덱싱 상태, 리비전 및 임베딩 신선도(embedding_fresh)를 단건 조회.
        임베딩이 아직 없거나 오래된 보고서도 상태를 확인할 수 있도록 LEFT JOIN을 사용하는 구조.
        """
        sql = text(
            "SELECT r.report_id,c.code AS category_code,r.index_status,r.revision, "
            "COALESCE((" + FRESH + "),false) AS embedding_fresh "
            "FROM public.reports r JOIN public.report_categories c ON c.category_id=r.category_id "
            "LEFT JOIN public.report_embeddings e ON e.report_id=r.report_id WHERE r.report_id=:rid AND (CAST(:cat AS text) IS NULL OR c.code=:cat)"
        )
        with self.db.read() as conn:
            row = (
                conn.execute(sql, {"rid": report_id, "model": MODEL, "cat": category})
                .mappings()
                .first()
            )
            return (
                {"status": "found", **dict(row)}
                if row
                else {"status": "not_found", "report_id": report_id}
            )

    def search_by_title(self, keyword, category, limit):
        """제목에 검색어가 포함된 보고서를 report_id 오름차순으로 제한 건수만큼 조회.
        LIKE 와일드카드(%, _) 이스케이프 누락으로 인한 의도치 않은 패턴 매칭을 막기 위해 strpos 사용.
        """
        # strpos는 %, _도 일반 문자로 취급한다. 대소문자는 DB의 lower 규칙을 따른다.
        sql = text("""SELECT report_id, title, category_code
            FROM public.report_read_view
            WHERE strpos(lower(title), lower(:keyword)) > 0
              AND (CAST(:cat AS text) IS NULL OR category_code = :cat)
            ORDER BY report_id ASC LIMIT :limit""")
        with self.db.read() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    sql,
                    {
                        # TODO D32-A03-04: 제목 SQL의 Category bind parameter를 연결하세요.
                        "keyword": keyword,
                        "cat": category,
                        "limit": limit,
                    },
                ).mappings()
            ]
        return {
            "status": "found" if rows else "not_found",
            "keyword": keyword,
            "rows": rows,
        }

    def get_report_detail(self, report_id, category):
        """단일 보고서의 메타정보와 본문 앞부분(최대 3000자 preview) 및 절단 여부를 조회.
        벡터 적격 여부와 무관하게 원문 확인이 가능하도록 읽기 뷰를 직접 조회하고,
        초장문 본문으로 인한 LLM 컨텍스트 폭발을 막기 위해 3000자로 상한을 제한.
        """
        # Vector 적격 여부와 별개. 본문은 최대 3000자 preview만 반환한다.
        sql = text("""SELECT report_id, title, category_code, revision,
                left(content, 3000) AS content_preview,
                char_length(content) > 3000 AS truncated
            FROM public.report_read_view
            WHERE report_id = :rid
              AND (CAST(:cat AS text) IS NULL OR category_code = :cat)""")
        with self.db.read() as conn:
            # TODO D32-A03-05: 상세 SQL의 Category bind parameter를 연결하세요.
            row = (
                conn.execute(sql, {"rid": report_id, "cat": category})
                .mappings()
                .one_or_none()
            )
        return {
            "status": "found" if row is not None else "not_found",
            "report_id": report_id,
            "row": dict(row) if row is not None else None,
        }

    def count_reports_by_category(self, category):
        """카테고리 마스터 기준으로 등록된 전체 보고서 건수를 집계.
        보고서가 0건인 카테고리도 결과에 포함하고 벡터 수와 혼동되지 않도록 마스터 기준 LEFT JOIN 사용.
        """
        # 등록 보고서 수. Vector 수나 상세 VIEW 행 수를 세는 쿼리가 아니다.
        sql = text("""SELECT c.code AS category_code, COUNT(r.report_id) AS report_count
            FROM public.report_categories c
            LEFT JOIN public.reports r ON r.category_id = c.category_id
            WHERE (CAST(:cat AS text) IS NULL OR c.code = :cat)
            GROUP BY c.code ORDER BY c.code""")
        with self.db.read() as conn:
            rows = [dict(r) for r in conn.execute(sql, {"cat": category}).mappings()]
        return {"status": "found", "rows": rows}

    def snapshot(self):
        """고정된 전체 테이블의 행 수와 결정적 SHA-256 다이제스트를 단일 스냅샷으로 추출.
        민감한 원문이나 내부 데이터를 노출하지 않으면서 DB 상태의 변경 여부를 정밀하게 검증하기 위함.
        """
        # 고정된 테이블 목록만 사용. 내용/비밀번호를 출력하지 않고 row count와 digest만 저장.
        with self.db.read() as conn:
            # 여러 테이블을 순회하는 동안 일관된 시점의 스냅샷을 유지하기 위해 REPEATABLE READ 격리 수준 고정
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            result = {}
            for table in TABLES:
                # 행 순서를 정렬(ORDER BY j)한 뒤 합쳐 실행 시점과 무관하게 동일한 SHA-256 해시 보장
                sql = text(
                    "SELECT count(*) AS count, encode(sha256(convert_to(COALESCE(string_agg(j, E'\\n' ORDER BY j),''),'UTF8')),'hex') AS sha256 "
                    f"FROM (SELECT row_to_json(t)::text AS j FROM public.{table} t) s"
                )
                result[table] = dict(conn.execute(sql).mappings().one())
            return result


"""전체 구조 평가 및 설계 의도 요약.
1. 보안 및 인젝션 방어 : 모든 동적 값을 SQLAlchemy text() 바인드 파라미터로만 전달하고 테이블 목록(TABLES)을 화이트리스트 상수로 고정해 SQL 인젝션을 원천 차단한 구조.
2. 데이터 정합성 보장 : FRESH 조건으로 임베딩 차원·모델·해시 일치를 검증하고, snapshot()에서는 REPEATABLE READ 격리 수준과 정렬 직렬화로 결정적 무결성 해시를 생성.
3. 검색 안정성 및 비용 통제 : strpos 기반 안전 검색, 3000자 본문 preview 절단, 0건 포함 LEFT JOIN 집계 등 운영 환경의 엣지 케이스를 꼼꼼히 방어하는 설계.
"""
