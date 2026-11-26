> 이 문서는 프로젝트 시작 시점의 초기 계획이며, 실제 구현과 달라진 부분은 [README 3장](../../README.md#3-아키텍처)을 참고하세요.

FinRate 프로젝트 브리핑 (Kiro 필독)

안녕, Kiro. 이 문서는 네가 이 프로젝트에서 코드를 작성하기 전에 반드시 이해해야 할 내용을 정리한 거야. "기능이 많은 서비스"보다 금융 시스템답게 정확하고 안전하게 동작하는 서비스를 만드는 게 목표야.

1. 무엇을 만드는가

FinRate: 금융감독원 '금융상품 한눈에' 오픈API로 은행 예·적금 금리를 매일 수집하고, 광고 금리가 아니라 세후 실수령 이자 기준으로 상품을 비교해 주는 웹 서비스.

사용자: 목돈을 어디에 넣어야 이자를 가장 많이 받는지 모르는 사회초년생·대학생
핵심 가치: "연 4.0%"라는 숫자 대신 "1,000만 원을 12개월 넣으면 손에 쥐는 돈은 ○○원"을 보여준다.
2. 일정과 우선순위 (중요)

마감이 매우 짧다(오늘 안). 아래 순서대로 진행하고, 앞 단계가 끝나기 전에 뒤 단계로 넘어가지 마.

순위	기능	완료 기준
1	이자 계산 도메인 로직	app/domain/interest.py + pytest 통과
2	금리 수집 배치	모킹 테스트 통과, 로컬에서 실제 API로 1회 수집 성공
3	비교 API + 화면	GET /에서 상품 목록이 세후 수령액 순으로 보임
4	배포 연결	/health 응답, Docker 이미지로 실행 확인

하지 말 것 (범위 밖): 회원가입/로그인, LLM 우대조건 해석, 알림 기능, React 등 별도 프론트엔드, 마이그레이션 도구(Alembic) 도입. 이것들은 README의 '향후 계획'에만 적는다.

3. 외부 API: 금융감독원 금융상품통합비교공시
정기예금: GET https://finlife.fss.or.kr/finlifeapi/depositProductsSearch.json
적금: GET https://finlife.fss.or.kr/finlifeapi/savingProductsSearch.json
파라미터: auth(인증키), topFinGrpNo=020000(은행), pageNo
응답 구조(예상): result.baseList(상품 기본정보), result.optionList(금리 옵션), result.max_page_no
baseList 주요 필드: fin_co_no, kor_co_nm(은행명), fin_prdt_cd, fin_prdt_nm, join_way, spcl_cnd(우대조건), join_member, max_limit
optionList 주요 필드: fin_co_no, fin_prdt_cd, intr_rate_type(S=단리, M=복리), intr_rate_type_nm, save_trm(개월), intr_rate(기본금리), intr_rate2(최고우대금리)
적금 optionList에는 rsrv_type(S=정액적립, F=자유적립)이 추가로 있다.
⚠️ 위 필드명은 실제 응답과 다를 수 있다. 구현 전에 실제 응답 한 건을 받아서 확인하고, 다르면 실제 응답 기준으로 맞춘 뒤 나에게 알려줘.
금리 값이 null인 옵션은 건너뛴다.
4. 데이터 모델
Product: 상품 기본정보 (유니크: fin_co_no + fin_prdt_cd + product_type)
product_type: deposit | saving
RateSnapshot: 일자별 금리 스냅샷
snapshot_date, fin_co_no, fin_prdt_cd, product_type, intr_rate_type, save_trm, rsrv_type(적금만, 예금은 빈 값), intr_rate, intr_rate2
유니크 키: (snapshot_date, fin_co_no, fin_prdt_cd, product_type, intr_rate_type, save_trm, rsrv_type)
같은 날 배치를 두 번 돌려도 중복 저장되면 안 된다(멱등성).
금리 컬럼은 Numeric(5, 2), 금액은 Numeric(15, 0). float 금지.
테이블은 앱 시작 시 Base.metadata.create_all()로 생성한다 (MVP라 마이그레이션 없음).
SQLite(로컬)와 MySQL(운영) 둘 다에서 동작해야 하므로 DB 전용 문법은 피한다. upsert는 "조회 후 있으면 update, 없으면 insert" 방식으로 단순하게 구현해도 된다.
5. 이자 계산 규칙 (app/domain/interest.py)

r = 연이율 / 100, n = 개월 수

구분	공식
예금 단리	원금 × r × n/12
예금 월복리	원금 × ((1 + r/12)^n − 1)
적금 단리	월납입액 × (r/12) × n(n+1)/2
적금 월복리	Σ(k=1..n) 월납입액 × ((1 + r/12)^k − 1)
이자소득세 15.4% (비과세·세금우대는 MVP 제외)
결과: 원금 합계, 세전 이자, 세금, 세후 이자, 세후 수령액 — 모두 Decimal, 원 미만 절사(ROUND_DOWN)
검증용 정답 케이스: 예금 단리, 1,000만 원, 12개월, 3.5% → 세전 350,000 / 세금 53,900 / 세후 이자 296,100 / 수령액 10,296,100
잘못된 입력(금액 ≤ 0, 기간 ≤ 0, 금리 < 0)은 ValueError
이 모듈은 DB·HTTP를 몰라야 하는 순수 함수로 만든다.
6. 배포 환경과의 약속 (절대 바꾸지 말 것)

인프라(infra/, Terraform)와 CI/CD(.github/workflows/deploy.yml)는 이미 완성되어 있다. 앱 코드는 아래 약속만 지키면 그대로 배포된다. infra/와 workflow 파일은 내가 요청하지 않는 한 수정하지 마.

진입점: app.main:app (Dockerfile이 uvicorn app.main:app --port 8000으로 실행)
포트: 8000
헬스체크: GET /health → 200 {"status": "ok", "last_snapshot_date": "YYYY-MM-DD" | null}
DB가 비어 있어도 200을 반환해야 한다 (배포 직후 헬스체크가 실패하면 배포 실패로 처리됨).
환경변수 (전부 app/config.py에서 읽기):
DATABASE_URL — 운영: mysql+pymysql://..., 로컬 기본값: sqlite:///./finrate.db
FINLIFE_API_KEY — 금감원 인증키
ADMIN_TOKEN — 수동 수집 API 보호용
TZ=Asia/Seoul
수동 수집: POST /admin/collect, 헤더 X-Admin-Token이 ADMIN_TOKEN과 다르면 401
자동 수집: APScheduler로 매일 06:00 (Asia/Seoul). 단, 테스트 실행 중에는 스케줄러가 뜨지 않게 해줘.
의존성은 requirements.txt에만 추가한다. 새 패키지를 추가하면 이유를 알려줘.
GitHub Actions가 pytest -q를 실행하므로 테스트는 네트워크·실제 API 키 없이 통과해야 한다.
7. 보안·품질 원칙
API 키, DB 비밀번호 등 비밀값을 코드·로그·테스트·커밋에 절대 넣지 않는다. 로그에 URL을 찍을 때도 auth 값은 가린다.
외부 API 호출: 타임아웃 10초, 지수 백오프 최대 3회 재시도, 최종 실패는 로그 후 다음 페이지/상품 계속 진행.
print 대신 logging.
사용자 입력(금액·기간)은 FastAPI/Pydantic으로 검증하고, 잘못된 값은 422가 아니라 화면에서는 친절한 메시지로 보여준다.
화면에는 항상 **기준일(수집일)**을 표시하고, 하단에 "실제 금리와 조건은 각 금융회사에서 확인하세요" 문구를 넣는다.
8. 너와 일하는 방식
작업 전에 무엇을 바꿀지 짧게 말해주고, 큰 구조 변경이나 범위 밖 기능은 먼저 물어봐줘.
코드를 쓰면 테스트도 같이 쓰고, 테스트를 실제로 돌려서 결과를 보여줘.
나는 면접에서 이 코드를 직접 설명해야 해. 그러니 핵심 설계 결정(멱등 upsert, Decimal 사용, 재시도 정책 등)에는 왜 그렇게 했는지 짧은 주석을 달아줘.
문제가 생겨서 해결한 경우(에러, 설계 변경)는 docs/troubleshooting.md에 "문제 → 원인 → 해결 → 배운 점" 형식으로 한 줄씩이라도 기록해줘. 이건 내 자기소개서 소재가 된다.
확실하지 않은 건 추측해서 채우지 말고 나에게 물어봐줘.