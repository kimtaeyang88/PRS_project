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

## 로컬 감사 파일 관리

`create_message_service()`는 `JsonlAudit`를 기본 기록기로 연결합니다. `generate_confirmation()`이 생성 시작과 결과를 각각 한 줄씩 기록합니다. Langfuse를 켜면 같은 기록을 원격 기록기에도 전달합니다.

- 기본 경로는 `~/.local/share/prs-message/audit.jsonl`입니다. 배포 시에는 실행 계정 전용 영속 디렉터리를 지정합니다. Linux·macOS의 로컬 파일 시스템에서 같은 경로를 사용하는 워커는 `.lock` 파일을 통해 쓰기와 순환 순서를 맞춥니다. 새 로그와 잠금 파일의 권한은 `0600`입니다.
- UTC 날짜가 바뀐 뒤 첫 기록을 쓰거나 다음 한 줄이 용량 제한을 넘기면 기존 파일을 `audit.jsonl.<UTC 순환 시각>.<고유값>.bak`으로 보관하고 새 파일에 씁니다. 시작과 결과가 서로 다른 파일에 있을 수 있으므로 `attempt_id`로 대조합니다.
- 파일 생성 및 순환 시 이 기록기의 보관 파일 중 마지막 수정 후 보관 일수가 지난 파일과 보관 개수를 초과한 오래된 파일을 정리합니다. 기록이 없는 동안에는 정리 작업이 실행되지 않습니다. 외부에서 바꾼 `audit.jsonl.1` 등의 파일은 별도 관리합니다.
- 기본값은 파일당 10 MiB, 보관 파일 7개, 보관 기간 7일입니다. 새 파일부터 같은 설정으로 정상 순환하면 활성 파일 포함 최대 80 MiB입니다. 설정을 줄여도 기존 파일을 잘라내지는 않습니다. 운영 환경의 보관 기준과 디스크 여유 공간에 맞게 조정합니다.
- 정리에 실패하면 `message.audit.prune_failed`, 디스크 부족 등으로 쓸 수 없으면 `message.audit.write_failed` 경고와 오류 번호를 확인합니다. 메시지 생성과 다른 기록기 처리는 계속됩니다. 저장하지 못한 기록은 자동 복구되지 않습니다.

## Langfuse 연결

저장소 루트의 [.env.example](../../../.env.example)에서 메시지 감사 로그 항목을 같은 폴더의 `.env`에 추가합니다. 기본값은 로컬 파일 기록입니다. 팀 Langfuse 서버에도 기록하려면 HTTPS 주소와 두 키를 입력하고 `MESSAGE_LANGFUSE_ENABLED=true`로 변경합니다.

`wire_message()`와 단독 실행 모두 `create_message_service()`에서 감사 기록기를 만들기 전에 `load_dotenv()`로 루트 `.env`를 읽습니다. 실행 폴더에 관계없이 같은 파일을 사용하며, 서버에 이미 설정된 값이 우선합니다. 파일이 없으면 환경변수와 기본값을 사용합니다. 파일 변경 후에는 프로세스를 다시 시작합니다.

`backend`에서 다음 명령으로 Python을 시작한 뒤 아래 합성 데이터 예시를 실행합니다.

```sh
uv run --locked python
```

개발 환경의 기본 의존성에 SDK가 포함됩니다. 개발 의존성을 제외한 배포에서는 `uv sync --locked --no-dev --extra observability`로 설치합니다. 비밀키는 코드, 공유 문서, Git에 기록하지 않습니다.

| 환경 변수 | 설정 |
| --- | --- |
| MESSAGE_AUDIT_PATH | 로컬 JSONL 기록 경로. 기본 `~/.local/share/prs-message/audit.jsonl` |
| MESSAGE_AUDIT_MAX_BYTES | 파일별 최대 바이트 수. 기본 10485760, 최소 1024 |
| MESSAGE_AUDIT_BACKUP_COUNT | 활성 파일을 제외한 최대 보관 파일 수. 기본 7, 최소 1 |
| MESSAGE_AUDIT_RETENTION_DAYS | 보관 파일의 마지막 기록 이후 보관 일수. 기본 7, 최소 1 |
| MESSAGE_LANGFUSE_ENABLED | 기본 꺼짐. 전송을 허용할 때만 true |
| LANGFUSE_BASE_URL | 팀 서버 HTTPS 기본 URL |
| LANGFUSE_PUBLIC_KEY | 해당 프로젝트 공개키 |
| LANGFUSE_SECRET_KEY | 해당 프로젝트 비밀키 |
| LANGFUSE_TRACING_ENABLED | SDK 추적 설정. 예시는 true이며 false이면 원격 추적 꺼짐 |

파일 제한값은 정수로 입력합니다. 잘못된 값은 `message.audit.invalid_setting` 경고를 남기고 해당 항목의 기본값을 사용합니다.

메시지 모듈은 Langfuse SDK의 `create_event()`로 팀 Langfuse 서버에 감사 기록을 보냅니다. 실행 ID는 `trace_context`에 전달합니다. SDK 내부에서 OpenTelemetry를 사용하므로 `uv.lock`에 관련 패키지가 남습니다. 별도의 수집 서버나 DB를 설치할 필요는 없습니다.

다른 라이브러리가 자동으로 수집한 AI 입력을 제외하기 위해 [Langfuse의 전송 필터](https://langfuse.com/docs/observability/sdk/advanced-features)인 `is_langfuse_span`을 사용합니다. 같은 프로세스에서 같은 공개키를 쓰면 SDK는 최초 설정을 공유합니다. 다른 기능이 같은 키로 Langfuse에 직접 남기는 기록도 해당 프로젝트에 표시됩니다. 공통 클라이언트를 먼저 만드는 경우 그곳에도 같은 필터를 적용합니다.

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

출력된 ID로 로컬 JSONL에서 같은 시도의 `started`와 `generated` 두 건을 확인합니다. 원격 기록을 켠 경우 Langfuse에서도 같은 Trace ID로 `message.confirmation.generate.started`와 `message.confirmation.generate.generated`를 대조합니다.

© 2026 axfehlerlee (이정은). All rights reserved.
