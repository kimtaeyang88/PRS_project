# 모노레포 FSD·DDD 구조 가이드

> 처음 읽는다면 [요약 문서](../architecture.md)부터 본다. 이 문서는 이유·근거·세부 규칙을 담은 상세 문서다.

## 1. 왜 이 구조인가

풀려는 문제는 두 가지다.
- 한 기능을 고칠 때 영향이 어디까지 번지는지 알기 어렵다.
- HTTP, 스케줄러, 워커처럼 실행 진입점이 늘 때마다 같은 로직이 복사된다.

이 가이드는 세 원칙으로 이 문제를 다룬다.

| 원칙 | 뜻 | 가져온 곳 |
|:--|:--|:--|
| 단방향 의존 | 위 레이어는 아래 레이어만 import한다. 아래는 위를 모른다 | FSD 레이어 규칙 (공식) |
| 슬라이스 격리 | 같은 레이어의 슬라이스끼리는 import하지 않는다 | FSD 슬라이스 규칙 (공식). FSD는 entities끼리만 `@x` 표기법 예외를 둔다. 이 가이드의 백엔드는 예외를 두지 않는다 |
| 의존성 역전 (Dependency Inversion) | 업무 규칙(domain)은 기술(DB, LLM, 웹 프레임워크)을 모른다. 기술 쪽이 업무 규칙이 정한 인터페이스를 구현한다 | DDD 레이어드 아키텍처. Evans는 핵심 목표를 도메인 격리로 두고, 헥사고날 아키텍처 같은 관련 패턴이 "그만큼 또는 더 잘" 맞을 수 있다고 적었다 (공식). 의존성 역전 방식을 고른 것은 이 가이드의 선택이다 |

FSD 적용 범위에 대한 주의:
- FSD 공식 문서는 적용 대상을 "프론트엔드(웹·모바일·데스크톱 UI)이고 라이브러리가 아닌 애플리케이션"으로 정한다 (공식).
- 따라서 프론트엔드는 FSD를 그대로 쓴다. 백엔드는 FSD의 **원칙(단방향 의존, 슬라이스 격리, Public API)을 빌려 오고**, 슬라이스 안은 DDD 4계층으로 나눈다. 백엔드 구조를 "FSD 준수"라고 부르지 않는다.

## 2. 용어

| 용어 | 이 가이드에서의 뜻 | 예 |
|:--|:--|:--|
| 레이어 (layer) | 최상위 폴더. 위아래 순서가 있다 | `features/`, `shared/` |
| 슬라이스 (slice) | 레이어 안을 업무 단위로 나눈 폴더 | `features/auth/` |
| 세그먼트 (segment) | 슬라이스 안을 기술 목적으로 나눈 폴더. 백엔드에서는 DDD 4계층이 세그먼트 자리에 들어간다 | `features/auth/domain/` |
| 포트 (port) | 안쪽 계층이 "이런 기능이 필요하다"고 정한 인터페이스. Python에서는 `Protocol` | `MailSender`, `DocumentRepository` |
| 어댑터 (adapter) | 포트를 실제 기술로 구현한 클래스 | `SmtpMailSender`, `PostgresDocumentRepository` |
| Public API (슬라이스 Public API) | 슬라이스가 다른 코드에 공개하는 Python 이름 목록(모듈 인터페이스). `__init__.py`의 `__all__`. HTTP 엔드포인트(REST API)와는 다르다 | `from features.auth import AuthService` |
| 조립 지점 (composition root) | 어댑터를 만들고 포트에 연결하는 유일한 곳. 이 가이드에서는 `wiring/` | `wiring/auth.py` |
| 진입점 (entrypoint) | 프로세스가 시작되는 곳 | HTTP 서버, 스케줄러, 워커 |

### 2.1 같은 단어, 다른 뜻

| 단어 | 프론트엔드 FSD (공식 문서 기준) | 이 가이드의 백엔드 | DDD 원래 뜻 |
|:--|:--|:--|:--|
| features | 사용자가 하려는 주요 상호작용 중 여러 화면에서 재사용되는 기능. 예: 여러 편집기에 공통으로 붙는 댓글. 모든 것을 feature로 만들지는 않는다 (FSD Overview, Layers) | **도메인 단위 슬라이스** (예: auth, document) | 해당 없음 |
| entities | 프로젝트가 다루는 비즈니스 대상 (예: user, product) (FSD Overview) | 쓰지 않음 | Entity = 식별자로 구분되는 객체 |
| model | 데이터 모델 세그먼트: 스키마, 인터페이스, 스토어, 비즈니스 로직 (FSD Overview) | 쓰지 않음. `domain/`이 대신한다 | 도메인 모델 |
| shared | 재사용 코드. 프로젝트·업무와 떨어진 코드가 중심이지만 꼭 그렇지는 않다(업무 색이 있는 UI도 둘 수 있다). 백엔드·외부 라이브러리와의 연결(API 클라이언트 등)도 여기 둔다 (FSD Overview, Layers) | 업무 규칙을 두지 않는 공통 코드 | Shared Kernel = 여러 컨텍스트가 합의해 공유하는 모델 일부 |
| service | 해당 없음 | application 서비스 = 유스케이스 묶음 | Domain Service = 특정 엔티티에 속하지 않는 도메인 규칙 |

- 외부 연동 인터페이스(알림 발송, 워크플로 엔진 등)는 "도메인 서비스"가 아니라 **포트**로 부르고 `ports` 모듈에 둔다. 이름이 섞이면 업무 규칙과 외부 연동의 경계가 흐려진다.

## 3. 모노레포 전체 그림

```
repo/
├── frontend/     FSD 공식 규칙 (app / pages / widgets / features / entities / shared)
└── backend/      FSD 원칙 + 슬라이스 내부 DDD 4계층 (4~14절)
```

- 두 앱은 HTTP API로만 연결된다. 프론트엔드가 백엔드 코드를 import하거나 그 반대로 하지 않는다. 타입 공유 방식과 도구는 이 문서에서 다루지 않는다.
- 공통 규칙: 업무 이름으로 슬라이스를 나눈다, 슬라이스마다 Public API를 둔다, 같은 레이어 슬라이스끼리 import하지 않는다.
- 다른 점: 레이어 이름과 세그먼트 구성. 2.1의 표처럼 `features`는 두 앱에서 뜻이 다르다.

## 4. 백엔드 최상위 레이어

```
backend/
├── entrypoints/     진입점: api.py, scheduler.py, worker.py
├── wiring/          조립 지점: 슬라이스마다 <이름>.py
├── workflows/       여러 도메인을 엮는 흐름 (10절)
├── features/        도메인 슬라이스 (서로 독립)
├── shared/          업무와 무관한 공통 코드
└── tests/           테스트 (4.1)
```

의존 방향(위가 아래만 import):

```
entrypoints → wiring → workflows → features → shared
```

| 레이어 | 넣는 것 | 넣지 않는 것 |
|:--|:--|:--|
| entrypoints | FastAPI 앱 생성·라우터 등록, 스케줄 등록, 워커 시작, 프로세스 수명 관리 | 업무 로직, 어댑터 생성 |
| wiring | 어댑터 생성, 포트 ↔ 어댑터 연결, 공장 함수 | 업무 로직, 라우터 정의 |
| workflows | 둘 이상의 도메인을 엮는 흐름 | 한 도메인 안에서 끝나는 흐름 |
| features | 도메인별 4계층 코드 | 다른 슬라이스 import |
| shared | 설정 로딩, 로거, 공통 예외, DB 연결 풀, LLM 클라이언트 공통 설정 | 특정 도메인의 규칙이나 이름 |

- 진입점은 `entrypoints/` **패키지** 안에 둔다. 루트에 `main.py` 같은 단일 모듈로 두면 import-linter가 "root_packages는 패키지여야 한다"며 검사를 거부한다 (로컬 시험).

### 4.1 테스트 (`tests/`)

```
backend/tests/
├── features/
│   └── document/
│       ├── domain/            도메인 규칙 단위 테스트
│       ├── application/       유스케이스 테스트 (포트는 가짜 구현으로)
│       ├── infrastructure/    어댑터 통합 테스트 (DB·외부 API)
│       └── presentation/      HTTP·작업 함수 테스트
├── workflows/
│   └── daily_briefing/
└── conftest.py                공통 픽스처
```

- 테스트 트리는 소스 트리(`features/<도메인>/<계층>/`)와 같은 모양으로 둔다. 어떤 코드의 테스트를 같은 경로에서 찾게 하기 위해서다.
- `tests`는 import-linter의 root_packages에 넣지 않는다. 테스트는 가짜 구현이나 어댑터를 직접 만들어야 하므로 레이어 규칙에서 뺀다.
- application 테스트는 포트의 가짜 구현을 넣어 돌린다. FastAPI 경로 테스트는 `app.dependency_overrides`로 가짜 서비스를 연결한다 (8절).

## 5. 슬라이스(features) 규칙

### 5.1 무엇을 슬라이스로 만드는가

| 질문 | 예 | 판정 |
|:--|:--|:--|
| 자기 데이터와 규칙을 소유하는가 | auth(사용자·토큰), document(자료·요약) | **도메인 → 슬라이스** |
| 하나의 동작인가 | login, logout | 도메인 안의 **유스케이스** → `features/auth/application/` |
| 남의 데이터를 모아 보여 주기만 하는가 | dashboard | **화면·조합** → 프론트엔드 `pages/` (5.3) |
| 여러 도메인을 순서대로 엮는가 | 매일 자료 수집 → 보고서 생성 → 알림 | **흐름** → `workflows/` (10절) |

- 동작(login)을 도메인(auth)과 다른 슬라이스로 나누면, login이 auth의 사용자·토큰 모델을 import해야 해서 슬라이스 격리 규칙과 바로 부딪친다.

### 5.2 슬라이스끼리의 관계

- 같은 레이어 슬라이스끼리 import하지 않는다 (FSD 공식 규칙을 백엔드에 적용). FSD는 entities 사이의 참조에 한해 `@x` 표기법(상대 슬라이스 전용 Public API) 예외를 두지만 (공식), 이 가이드의 백엔드는 이 예외를 쓰지 않고 아래 두 방법으로 푼다.
- 한 도메인이 다른 도메인의 데이터·동작을 필요로 하면, 둘을 엮는 흐름으로 보고 `workflows/`로 올린다. workflows는 위 레이어라 두 슬라이스의 Public API를 모두 쓸 수 있다.
- 흐름이 아니라 조회만 필요하면, 필요한 쪽 application에 조회 포트를 정의하고 wiring에서 상대 슬라이스의 Public API로 구현해 연결하는 방법도 있다.

### 5.3 화면 조합(dashboard)

- 기본: 프론트엔드 `pages/dashboard`가 여러 API를 호출해 조합한다. FSD는 특정 화면에만 쓰이는 조합을 pages에 두라고 한다 (공식).

## 6. 슬라이스 내부 4계층 (의존성 역전)

```
features/document/
├── __init__.py          Public API (7절)
├── domain/              엔티티·값 객체·도메인 규칙, ports.py(저장소 인터페이스)
├── application/         유스케이스 서비스, ports.py(외부 서비스 인터페이스)
├── infrastructure/      어댑터: DB 저장소, LLM 호출, langgraph/, 외부 API 클라이언트
└── presentation/        routers/v1/, schemas.py, dependencies.py(provide_*), jobs.py
```

의존 방향:

```
presentation    infrastructure      ← 둘은 서로 import하지 않는다
       ↘           ↙
       application
           ↓
         domain                     ← 표준 라이브러리만
```

| 계층 | 넣는 것 | 금지 |
|:--|:--|:--|
| domain | 엔티티, 값 객체, 상태 enum, 도메인 규칙 함수, 저장소 포트 | 웹·DB·LLM 프레임워크 import. 단 pydantic은 허용한다(15절 확정) |
| application | 유스케이스(포트를 호출해 흐름을 진행), 외부 서비스 포트, 결과 타입 | 프레임워크 import(pydantic은 허용), 어댑터 생성 |
| infrastructure | 포트 구현(어댑터), 프레임워크 사용 코드 | presentation import |
| presentation | HTTP 라우터, 요청·응답 스키마, 스케줄·워커 작업 함수, provide_* 자리표시 | infrastructure import, 업무 판단 |

포트 위치:
- 저장소 포트(데이터를 저장·조회)는 `domain/ports.py`.
- 외부 서비스 포트(메일 발송, LLM 요약, 워크플로 엔진)는 `application/ports.py`. 유스케이스가 필요로 하는 기능이기 때문이다.

진입점의 종류와 무관하게 같은 구조를 쓴다:
- HTTP 라우터, 스케줄 작업, 워커 작업은 모두 presentation에 있고, 모두 application 유스케이스를 호출만 한다. 실행 계기만 다르고 같은 유스케이스를 공유한다.

## 7. Public API

```python
# features/document/__init__.py
"""document 슬라이스 Public API."""
from .application.service import DocumentService, SummaryResult

__all__ = ["DocumentService", "SummaryResult"]
```

- 공개하는 것: application 서비스와 그 결과 타입.
- 공개하지 않는 것: domain 내부, 어댑터, 라우터.
- 다른 레이어(workflows)는 `from features.document import DocumentService`처럼 Public API로만 가져온다. `features.document.infrastructure...` 같은 내부 경로를 쓰지 않는다.
- 예외는 wiring 하나다. 어댑터를 만들어야 하므로 infrastructure와 presentation.dependencies를 직접 import한다.
- Python은 언어 차원에서 내부 경로 import를 막지 않는다. 이 규칙은 13절의 린터가 지킨다.

## 8. 조립 지점 (wiring)

```
wiring/
├── __init__.py        wire_dependencies(app), 인프라 시작·종료, 공장 함수 공개
├── document.py
└── daily_briefing.py
```

규칙:
1. 어댑터 생성과 포트 연결은 wiring에서만 한다. 슬라이스 안에서 어댑터를 직접 만들지 않는다.
2. presentation은 연결 전 자리표시 함수를 둔다. 연결되지 않은 채 호출되면 바로 실패하게 한다.

   ```python
   # features/document/presentation/dependencies.py
   def provide_document_service() -> DocumentService:
       raise NotImplementedError("DocumentService가 바인딩되지 않았습니다.")
   ```

3. wiring은 슬라이스마다 **공장 함수**와 **FastAPI 연결 함수**를 함께 공개한다.

   ```python
   # wiring/document.py
   @cache                                   # 첫 호출 때 한 번 만든다
   def create_document_service() -> DocumentService:
       return DocumentService(PostgresDocumentRepository(), LangChainSummarizer())

   def wire_document(app: FastAPI) -> None:
       app.dependency_overrides[provide_document_service] = create_document_service
   ```

4. FastAPI 밖의 진입점(스케줄러, 워커)은 `Depends`를 쓸 수 없다. wiring의 공장 함수를 직접 호출한다.
5. 모듈 import 시점에 어댑터를 만들지 않는다. import만 해도 DB 연결이나 그래프 생성이 일어나면 테스트와 스크립트가 무거워진다. 공장 함수 안이나 프로세스 시작(lifespan)에서 만든다.

참고:
- `app.dependency_overrides`는 FastAPI 문서에서 테스트 때 의존성을 바꾸는 기능으로 소개된다 (공식). 이 가이드는 같은 기능을 운영 연결에도 쓴다. 테스트에서 다시 덮어쓸 때는 테스트 시작에 값을 바꾸고 끝에 원래 연결로 되돌린다.
- workflow의 공장 함수는 자기가 쓰는 슬라이스의 공장 함수를 호출해 조립한다(`create_daily_briefing()` → `create_document_service()`, …). 그래서 wiring은 workflows보다 위 레이어다.

## 9. 진입점

```
entrypoints/
├── api.py          FastAPI 앱: wire_dependencies(app), 라우터 등록, lifespan
├── scheduler.py    스케줄 등록: 작업 함수(presentation/jobs.py) + 공장 함수
└── worker.py       큐 소비: 작업 함수 + 공장 함수
```

- 세 진입점은 같은 코드베이스를 쓰고 실행 명령만 다르다. 따로 배포해도 코드를 나누지 않는다.
- 진입점에는 업무 판단을 두지 않는다. "언제 실행하는가"만 정하고, "무엇을 하는가"는 유스케이스에 맡긴다.

```python
# entrypoints/scheduler.py (개념 예, 스케줄러 도구는 범위 밖)
register(every="5m", job=lambda: send_digest_job(create_document_service()))
```

## 10. 여러 도메인을 엮는 흐름 (workflows)

판별:
- 한 도메인 안에서 끝나는 흐름 → 그 슬라이스 안.
- 둘 이상의 도메인을 엮는 흐름 → `workflows/<이름>/`.

```
workflows/daily_briefing/
├── __init__.py          Public API
├── domain/              흐름 고유 규칙 (예: 알림 제목 규칙)
├── application/         흐름 서비스: features Public API 호출
├── infrastructure/      흐름에 그래프 엔진이 필요하면 여기 (11절)
└── presentation/        jobs.py
```

```python
# workflows/daily_briefing/application/service.py
from features.document import DocumentService
from features.report import ReportService
from features.notification import NotificationService
```

- workflows는 features의 **Public API만** 쓴다. 내부 경로 import는 13절 계약이 막는다.
- workflows 슬라이스끼리도 서로 import하지 않는다.
- FSD와의 관계: FSD에도 여러 페이지에 걸친 상호작용을 담던 processes 레이어가 있었지만, 현재 폐기되었고 공식 문서는 이 레이어를 쓰지 말고 내용을 features와 app으로 옮기라고 권한다 (공식). 따라서 workflows는 FSD에 근거한 레이어가 아니다. 백엔드에서 여러 도메인을 엮는 흐름을 한곳에 모으려는 이 가이드의 선택이다.

## 11. 외부 프레임워크 배치 (LangGraph, LangChain, ORM, 외부 SDK)

원칙: 프레임워크는 **infrastructure에서, 포트 뒤에** 쓴다.

| 대상 | 위치 |
|:--|:--|
| LangGraph 그래프 정의·노드·도구·그래프 상태(State) | `infrastructure/langgraph/` |
| 그래프를 실행·재개하는 인터페이스 (예: `run`, `resume`) | `application/ports.py`의 워크플로 엔진 포트 |
| LangChain 모델 호출 | infrastructure 어댑터 (포트 예: `Summarizer`) |
| ORM 모델·세션 | infrastructure, 공용 연결 풀은 `shared/` |
| 외부 API SDK | infrastructure 어댑터 |
| 모델 이름·키·재시도 같은 공통 LLM 설정 | `shared/` |

- 그래프 상태(State) 타입도 infrastructure에 둔다. LangChain 메시지 타입이나 LangGraph 리듀서를 domain에 두면 domain이 프레임워크에 묶인다.
- 노드는 흐름 제어(다음 노드 선택, 포트 호출)만 한다. 승인 필요 여부, 임계값 같은 판단 규칙은 domain 함수로 두고 노드에서 호출한다. 그래프 안에 업무 규칙이 흩어지지 않게 하기 위해서다.
- 같은 그래프를 HTTP, 스케줄러, 워커가 함께 쓴다. 예: 워커가 실행하다 사람 승인에서 멈춘 그래프를 HTTP 승인 API가 같은 엔진 포트로 재개한다.
- 모든 흐름이 그래프 엔진을 필요로 하지는 않는다. LLM 판단, 분기 반복, 중단·재개가 없는 주기 작업(예: 큐에 쌓인 메일 발송, 외부 API 주기 호출)은 application 서비스만으로 충분하다.

## 12. 배치 판단표

[요약 문서](../architecture.md) 3절에 있다.

## 13. 규칙 강제

### 13.1 백엔드: import-linter

설정 (`backend/pyproject.toml`):

```toml
[tool.importlinter]
root_packages = ["entrypoints", "wiring", "workflows", "features", "shared"]
include_external_packages = true

tool.importlinter.contracts
name = "top layers"
type = "layers"
layers = ["entrypoints", "wiring", "workflows", "features", "shared"]

tool.importlinter.contracts
name = "features are independent"
type = "independence"
modules = ["features.*"]

tool.importlinter.contracts
name = "workflows are independent"
type = "independence"
modules = ["workflows.*"]

tool.importlinter.contracts
name = "slice inner layers (DIP)"
type = "layers"
containers = ["features.*", "workflows.*"]
layers = ["(presentation) | (infrastructure)", "(application)", "(domain)"]

tool.importlinter.contracts
name = "workflows use only features public API"
type = "forbidden"
source_modules = ["workflows"]
forbidden_modules = ["features.*.infrastructure", "features.*.presentation", "features.*.domain"]
allow_indirect_imports = true

tool.importlinter.contracts
name = "domain and application stay framework-free"
type = "forbidden"
source_modules = ["features.*.domain", "features.*.application", "workflows.*.domain", "workflows.*.application"]
forbidden_modules = ["fastapi", "langchain_core", "langgraph", "sqlalchemy"]
```

계약별로 잡는 위반 (로컬 시험: 위 설정 그대로, import-linter 2.18, 위반을 하나씩 넣어 확인. 9종 모두 검출):

| 넣어 본 위반 | 잡은 계약 |
|:--|:--|
| 도메인 슬라이스끼리 직접 import | features are independent |
| domain이 infrastructure import | slice inner layers |
| application이 presentation import | slice inner layers |
| feature가 wiring import (역방향) | top layers 외 |
| workflow가 다른 도메인의 infrastructure 직접 import | workflows use only features public API |
| workflow끼리 import | workflows are independent |
| application이 웹 프레임워크(fastapi) import | domain and application stay framework-free |
| domain이 langgraph import | domain and application stay framework-free |
| application이 langchain_core import | domain and application stay framework-free |

설정 주의 (로컬 시험·공식 문서):
- `workflows use only ...` 계약에는 `allow_indirect_imports = true`가 필요하다. 없으면 정상 경로(Public API → application → domain)도 간접 import로 세어 실패한다. 이 옵션은 forbidden 계약의 공식 옵션이다 (공식, 로컬 시험).
- 외부 패키지를 금지하려면 최상위에 `include_external_packages = true`가 필요하고, 최상위 패키지 이름(`langgraph`)만 쓸 수 있다. `django.db.models` 같은 하위 경로는 안 된다 (공식).
- `containers`와 independence의 `features.*` 와일드카드는 동작했다. 슬라이스를 추가해도 계약 목록을 고칠 필요가 없다 (로컬 시험).
- 슬라이스 내부 계층 이름을 괄호로 감싸 선택 계층으로 둔다. 괄호가 없으면 계층 폴더가 하나라도 없는 슬라이스(예: infrastructure가 없는 workflow)에서 "Missing layer" 오류로 검사 전체가 멈춘다 (로컬 시험, 괄호 선택 계층은 공식 옵션).
- 금지 패키지는 설치되어 있지 않아도 import 문만으로 잡혔다(`langgraph`, `langchain_core`로 확인). 목록은 쓰는 프레임워크에 맞게 고친다 (로컬 시험).
- `layers`에서 `|`로 나열한 형제는 서로 import할 수 없고, `:`로 나열하면 서로 import할 수 있다. 한 줄에 둘을 섞으면 안 된다 (공식).

### 13.2 언제 돌리나

- 로컬: 커밋 전에 `lint-imports`.
- CI: 풀 리퀘스트마다 실행하고, 실패하면 머지하지 않는다.

## 14. 추가 절차 체크리스트

- 새 도메인: [요약 문서](../architecture.md) 4절.
- 새 workflow: 둘 이상의 도메인을 엮는지 확인 → features는 Public API로만 import → `wiring/<이름>.py`의 공장 함수가 도메인 공장 함수로 조립 → 실행 계기를 `entrypoints/`에 등록 → `tests/workflows/<이름>/`.
- 새 진입점: `entrypoints/<이름>.py`, 업무 로직 없음, FastAPI 밖이면 공장 함수 직접 호출.
- 새 외부 연동: 포트를 application(저장소면 domain)에 정의 → infrastructure에 어댑터 → wiring에서 연결 → 새 프레임워크의 최상위 패키지 이름을 금지 목록(13.1)에 추가.

## 15. 확정 기록 (2026-12-24)

- pydantic: domain과 application에서 쓴다. import-linter 금지 목록에 넣지 않는다.
- views 레이어: 두지 않는다. 화면 조합은 프론트엔드 pages가 맡는다.
- 테스트: 별도 `tests/` 트리에 둔다 (4.1).
- 프론트엔드 린터 설정, 프론트엔드·백엔드 타입 공유 도구: 이 문서에서 다루지 않는다.
- 금지 패키지 중 `sqlalchemy`는 시험하지 않는다.

## 16. 출처

- Feature-Sliced Design, "Overview" (2026-12-24 열람) — https://feature-sliced.design/docs/get-started/overview
- Feature-Sliced Design, "Layers" 레퍼런스 (2026-12-24 열람) — https://feature-sliced.design/docs/reference/layers
- Feature-Sliced Design, "Public API" 레퍼런스 (2026-12-24 열람) — https://feature-sliced.design/docs/reference/public-api
- FSD 문서 원문 대조: 공식 문서 저장소 https://github.com/feature-sliced/documentation 커밋 c944721(2026-12-14)의 overview·layers·public-api 원문
- Import Linter, "Layers" (v2.9 문서, 2026-12-24 열람) — https://import-linter.readthedocs.io/en/v2.9/contract_types/layers/
- Import Linter, "Forbidden" (v2.9 문서, 2026-12-24 열람) — https://import-linter.readthedocs.io/en/v2.9/contract_types/forbidden/
- FastAPI, "Testing Dependencies with Overrides" (2026-12-24 열람) — https://fastapi.tiangolo.com/advanced/testing-dependencies/
- Evans 2015, "Domain-Driven Design Reference", Layered Architecture 절 — https://www.domainlanguage.com/wp-content/uploads/2016/05/DDD_Reference_2015-03.pdf (2026-12-24 PDF 원문 확인)
- 로컬 시험: 2026-12-24, FastAPI + import-linter 2.18, Python 3.14. 도메인 슬라이스 2개 + workflow 1개 + 스케줄러 진입점으로 구성한 시험 저장소에서 13.1 설정 그대로 위반 9종 검출과 진입점(HTTP, 스케줄러) 동작을 확인했다.
