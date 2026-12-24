# 모노레포 FSD·DDD 구조 요약

> - 작성: 2026-12-24. 팀 검토 전 초안이다.
> - 독자: 처음 합류한 개발자. 매일 필요한 규칙만 적었다. 이유, 근거, 계층별 세부 규칙은 [상세 문서](references/architecture-reference.md)에 있다.

## chacha 적용 (이 저장소에서 정한 값, 프로젝트: 차를 부탁해)

- 도메인 목록: 미정(개발 논의 중). 이 문서의 예시 이름(auth, document 등)은 자리표시다.
- import-linter 설정은 실제 개발을 시작할 때 `backend/pyproject.toml`에 넣는다. 아직 적용하지 않았다.

## 1. 한눈 그림

```
repo/
├── frontend/          FSD (app / pages / widgets / features / entities / shared)
└── backend/
    ├── entrypoints/   실행 시작점: api.py, scheduler.py, worker.py
    ├── wiring/        객체 생성·연결
    ├── workflows/     여러 도메인을 엮는 흐름
    ├── features/      도메인별 코드 (auth, document, ...)
    │   └── <도메인>/
    │       ├── __init__.py      밖에 공개하는 이름 (Public API)
    │       ├── domain/          엔티티·업무 규칙·저장소 인터페이스
    │       ├── application/     유스케이스·외부 서비스 인터페이스
    │       ├── infrastructure/  DB·LLM·LangGraph·외부 API 구현
    │       └── presentation/    라우터·스키마·스케줄 작업 함수
    ├── shared/        설정·로거·공통 예외·DB 풀
    └── tests/         소스와 같은 모양
```

의존 방향 (화살표 방향으로만 import한다):

```
최상위:      entrypoints → wiring → workflows → features → shared
도메인 안:   presentation, infrastructure → application → domain
```

## 2. 규칙 8개

1. 위가 아래만 import한다. 아래 레이어는 위 레이어를 모른다.
2. 도메인끼리 import하지 않는다. `features/auth`가 `features/document`를 가져오지 않는다.
3. domain과 application은 프레임워크를 모른다. FastAPI, LangChain, LangGraph, ORM은 infrastructure에서만 쓴다. pydantic은 허용한다.
4. 도메인 밖에서는 `__init__.py`에 공개된 이름으로만 가져온다. `from features.document import DocumentService`는 되고, `features.document.infrastructure...`는 안 된다.
5. 객체 생성과 연결은 `wiring/`에서만 한다. 도메인 안에서 구현체를 직접 만들지 않는다.
6. 진입점(HTTP, 스케줄러, 워커)은 유스케이스를 호출만 한다. 업무 판단을 두지 않는다. FastAPI 밖의 진입점은 wiring의 `create_*()` 함수를 부른다.
7. 둘 이상의 도메인을 엮는 흐름은 `workflows/`에 둔다. 한 도메인 안에서 끝나면 그 도메인에 둔다.
8. 외부 기술은 인터페이스(포트) 뒤에 숨긴다. 인터페이스는 domain이나 application에 정의하고, 구현은 infrastructure에 둔다.

## 3. 이 코드는 어디에?

| 이 코드는                                         | 위치                                                                                                                |
| :------------------------------------------------ | :------------------------------------------------------------------------------------------------------------------ |
| HTTP 엔드포인트                                   | `features/<도메인>/presentation/routers/v1/`                                                                        |
| 요청·응답 스키마                                  | `features/<도메인>/presentation/schemas.py`                                                                         |
| 스케줄·워커 작업 함수                             | `features/<도메인>/presentation/jobs.py` (여러 도메인이면 `workflows/<이름>/presentation/jobs.py`)                  |
| 스케줄 등록, 워커 시작                            | `entrypoints/`                                                                                                      |
| 엔티티, 값 객체, 업무 규칙                        | `features/<도메인>/domain/`                                                                                         |
| 저장소 인터페이스                                 | `features/<도메인>/domain/ports.py`                                                                                 |
| 저장소 구현                                       | `features/<도메인>/infrastructure/`                                                                                 |
| 유스케이스                                        | `features/<도메인>/application/`                                                                                    |
| 외부 서비스 인터페이스 (메일, LLM, 워크플로 엔진) | `features/<도메인>/application/ports.py`                                                                            |
| LLM 호출, 외부 API 클라이언트                     | `features/<도메인>/infrastructure/`                                                                                 |
| LangGraph 그래프·상태·노드                        | 한 도메인: `features/<도메인>/infrastructure/langgraph/`, 여러 도메인: `workflows/<이름>/infrastructure/langgraph/` |
| 구현체 생성·연결                                  | `wiring/<도메인>.py`                                                                                                |
| 설정, 로거, 공통 예외, DB 풀                      | `shared/`                                                                                                           |
| 테스트                                            | `tests/features/<도메인>/<계층>/`                                                                                   |
| 대시보드 같은 화면 조합                           | 프론트엔드 `pages/`                                                                                                 |

## 4. 새 도메인 추가 체크리스트

- [ ] 도메인이 맞는지 확인: 자기 데이터와 규칙을 소유하는가? (하나의 동작이면 기존 도메인의 유스케이스, 화면 조합이면 프론트엔드 pages)
- [ ] `features/<이름>/`에 domain, application, infrastructure, presentation 만들기
- [ ] `__init__.py`의 `__all__`에 공개할 서비스와 결과 타입 적기
- [ ] `presentation/dependencies.py`에 `provide_*` 자리표시 함수
- [ ] `wiring/<이름>.py`에 `create_*()` 함수와 FastAPI 연결, `wiring/__init__.py`에 등록
- [ ] `entrypoints/api.py`에 라우터 등록
- [ ] `tests/features/<이름>/`에 테스트
- [ ] `lint-imports` 통과

## 5. lint-imports가 실패하면

| 실패한 계약                                | 뜻                                           | 고치는 방법                                                                             |
| :----------------------------------------- | :------------------------------------------- | :-------------------------------------------------------------------------------------- |
| top layers                                 | 아래 레이어가 위 레이어를 import했다         | 필요한 것을 아래 레이어로 내리거나, wiring에서 주입받는다                               |
| features are independent                   | 도메인끼리 import했다                        | 두 도메인을 엮는 흐름이면 workflows로 올린다                                            |
| workflows are independent                  | workflow끼리 import했다                      | 공통 부분을 해당 도메인(features)으로 내린다                                            |
| slice inner layers (DIP)                   | domain·application이 바깥 계층을 import했다  | 인터페이스를 안쪽에 정의하고 구현을 infrastructure에 둔 뒤 wiring에서 연결한다          |
| workflows use only features public API     | workflow가 도메인 내부 경로를 import했다     | `from features.<도메인> import ...`로 바꾸고, 없으면 그 도메인 `__init__.py`에 공개한다 |
| domain and application stay framework-free | domain·application이 프레임워크를 import했다 | 프레임워크 코드를 infrastructure 구현으로 옮기고 인터페이스 뒤에 둔다                   |

## 6. 더 알아야 할 때

[상세 문서](references/architecture-reference.md)에서 찾는다.

| 궁금한 것                                              | 상세 문서  |
| :----------------------------------------------------- | :--------- |
| 왜 이 구조인가, 프론트엔드 FSD와 무엇이 다른가         | 1~3절      |
| 슬라이스를 어떻게 나누나, 도메인끼리 데이터가 필요하면 | 5절        |
| 계층별로 넣는 것과 금지                                | 6절        |
| wiring 작성법, 테스트에서 연결 바꾸기                  | 8절, 4.1절 |
| LangGraph·LangChain 배치                               | 11절       |
| import-linter 설정과 계약 해설                         | 13절       |
