# 예약 완료 메시지 감사 로그

`wiring.create_message_service`와 `wire_message`를 통해 만든 서비스가 CHA-02 생성 시도를 기록합니다. 메시지 본문, 이름, 예약번호, 수신자, 업체, 원본 이벤트, 예외 원문은 감사 필드에 포함하지 않습니다.

| 상태 | 의미 |
| --- | --- |
| started | 생성 요청 처리 시작 |
| invalid_input | 이벤트 검증 실패 |
| unknown_company | 해당 업체의 서비스명 설정 없음 |
| render_failed | 템플릿 치환 실패 |
| generated | 제목과 본문 생성 성공. 발송 여부는 알 수 없음 |

## 실행 연결

상위 워크플로우가 업무 전용 UUID를 생성해 `service.generate_confirmation(payload, run_id=run_id)`로 전달합니다. 고객·예약 UUID는 사용하지 않습니다. 생략하면 매 호출마다 새 UUID를 만듭니다. 동일 업무를 재시도할 때는 같은 실행 UUID를 넘깁니다.

- `run_id`는 하이픈 없는 32자리 소문자 16진수로 기록합니다. Langfuse의 Trace ID와 같습니다.
- `attempt_id`는 개별 호출의 시작과 결과를 짝짓습니다. 중복 발송을 막는 키로 쓰지 않습니다.
- `occurred_at`은 UTC 기준입니다. `started`만 남은 시도는 결과를 확인해야 합니다.
- 기록은 생성 범위에 한정됩니다. 승인·발송·재시도 결정·보상은 해당 기능이 연결될 때 별도로 기록해야 합니다.

## 로컬 확인

`backend`에서 실행합니다. 테스트는 임시 파일과 합성 입력을 사용합니다. SDK 테스트는 HTTP 요청 직전에 전송을 가로챕니다.

```sh
uv sync --locked
uv run --locked pytest -q
```

기본 개발 의존성에 관측 SDK를 포함하므로 로컬과 백엔드 CI에서 전송 데이터 검사가 실행됩니다. 이 테스트는 합성 자격 증명과 가로챈 HTTP 요청을 사용합니다.

기본 기록 위치는 `~/.local/share/prs-message/audit.jsonl`입니다. 파일을 새로 만들 때 소유자만 읽고 쓰도록 설정합니다. 배포 환경에서는 `MESSAGE_AUDIT_PATH`에 쓰기 가능한 전용 영속 경로를 지정합니다. 운영 환경에서 보존 기간, 용량 한도, 순환 및 삭제 정책을 정합니다. 기록기는 파일을 매번 열고 닫으므로 외부에서 파일 이름을 바꾸면 다음 기록에서 원래 경로에 권한 0600으로 새 파일을 만듭니다. 보관 파일도 소유자만 접근할 수 있도록 유지합니다.

## Langfuse 연결

저장소 루트의 [env.sample](../../../env.sample)에서 메시지 설정을 복사해 루트 `.env`에 추가합니다. 기존 DB 설정은 유지합니다. 기본값으로는 로컬에만 기록합니다. Langfuse를 사용하려면 `.env`에 HTTPS 주소와 두 키를 입력하고 `MESSAGE_LANGFUSE_ENABLED=true`로 변경합니다.

`backend`에서 다음 명령으로 `.env`를 읽어 Python을 시작한 뒤 아래 합성 데이터 예시를 실행합니다. 이미 설정된 프로세스 환경변수가 파일의 값보다 우선합니다.

```sh
uv run --locked --env-file ../.env python
```

메시지 서비스는 생성 시점에 환경변수를 읽습니다. 다른 진입점에서는 기본 의존성인 `python-dotenv`의 `load_dotenv()`로 서비스 생성 전에 설정을 불러올 수도 있습니다.

개발 환경의 기본 의존성에 SDK가 포함됩니다. 개발 의존성을 제외한 배포에서는 `uv sync --locked --no-dev --extra observability`로 설치합니다. 비밀키는 코드, 공유 문서, Git에 기록하지 않습니다.

| 환경 변수 | 설정 |
| --- | --- |
| MESSAGE_AUDIT_PATH | 로컬 JSONL 기록 경로. 기본 `~/.local/share/prs-message/audit.jsonl` |
| MESSAGE_LANGFUSE_ENABLED | 기본 꺼짐. 전송을 허용할 때만 true |
| LANGFUSE_BASE_URL | 팀 서버 HTTPS 기본 URL |
| LANGFUSE_PUBLIC_KEY | 해당 프로젝트 공개키 |
| LANGFUSE_SECRET_KEY | 해당 프로젝트 비밀키 |
| LANGFUSE_TRACING_ENABLED | SDK 추적 설정. 예시는 true이며 false이면 원격 추적 꺼짐 |

Langfuse SDK는 OpenTelemetry를 기반으로 동작합니다. `LangfuseAudit`는 메시지 전용 `TracerProvider`를 직접 구성해 서비스 이름(`prs-message`)과 샘플링 설정을 전역 추적 설정과 분리합니다. 실행 ID는 Langfuse의 `trace_context`에 명시하고, 감사 필드만 전달합니다.

`message.audit.langfuse_unavailable` 경고가 나오면 SDK 설치와 주소·키 설정을 확인합니다. 원격 기록은 비동기입니다. FastAPI 앱 조립 시 라우터 등록 후 `wire_message()`를 한 번 호출하면, 정상 종료 시 기존 lifespan 정리가 끝난 뒤 `flush_audit()`를 작업 스레드에서 호출합니다. FastAPI 밖에서 서비스를 생성한 호출자는 종료 시 직접 호출합니다. `flush_audit()`는 대기 중인 전송을 처리하며 서버 저장을 보증하지 않습니다. 원격 장애 시 로컬에 성공적으로 기록한 로그는 유지되며 자동 재전송은 하지 않습니다.

### 합성 데이터 확인 예시

아래 예시는 Langfuse가 활성화된 경우 실제 추적 이벤트를 보냅니다. 고객 알림은 보내지 않습니다. 로컬 검증만 하려면 `MESSAGE_LANGFUSE_ENABLED=false`로 실행합니다.

```python
from uuid import uuid4
from tests.features.message.application.test_service import confirmation
from wiring import create_message_service

run_id = uuid4()
service = create_message_service(company_names={"AA": "테스트 업체"})
try:
    service.generate_confirmation(confirmation(), run_id=run_id)
finally:
    service.flush_audit()
    print(run_id.hex)
```

출력된 ID로 로컬 JSONL과 Langfuse 추적을 대조합니다. 같은 시도에 `message.confirmation.generate.started`와 `message.confirmation.generate.generated` 두 건이 있어야 합니다.

© 2026 axfehlerlee (이정은). All rights reserved.
