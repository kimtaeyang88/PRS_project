"""
<가능 기사 선별 실행>

요청(식별자)을 검증하고 저장소에서 입력을 다시 조회해 가능 기사를 선별
입력 오류는 예외 대신 넘김 데이터의 errors로 돌려주며, 오류가 하나라도 있으면 선별하지 않음

1. run_selection
    - 요청 검증 → 저장소 조회 → 입력 검증 → (재선별 대상만) 선별 → 넘김 데이터
2. 내부 헬퍼
    - _check_request : 요청 형식 확인 (company_id는 앞뒤 공백 없는 빈 값이 아닌 문자열)
    - _invalid : 요청 형식 오류(INVALID_REQUEST) 1건
    - _is_naive : 시각에 시간대가 없는지 확인
    - _roster_ids : 제외 기사 중 근무표에 없는 기사가 있을 때만 기사 명단 id를 조회
    - _check_inputs : 조회한 입력을 포트 계약만 믿지 않고 다시 확인 (시간대, 작업·근무표 중복, 재선별 대상, 제외 기사, 근무 구간 범위)
    - _window_issues : 출근 가능한 기사의 근무 구간이 shift 기준 시간 범위 안인지 확인 (WINDOW_OUT_OF_SHIFT)
    - _failed : 오류만 채운 넘김 데이터
    - _key_text : 작업 키를 "R01:INTAKE" 형태 문자열로
"""

from collections import Counter
from datetime import date, datetime

from features.driver.application.selection.handoff import (
    InputIssue,
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.load_inputs import (
    SelectionInputs,
    load_selection_inputs,
)
from features.driver.domain.job import JobKey
from features.driver.domain.ports import (
    AssignmentRepository,
    DriverJobRepository,
    DriverRepository,
)
from features.driver.domain.rules import KST, PlanningRules
from features.driver.domain.service.selection import select_candidates


def _key_text(key: JobKey) -> str:
    return f"{key.reservation_id}:{key.leg}"


def _failed(request: SelectionRequest, errors: list[InputIssue]) -> SelectionHandoff:
    """
    선별하지 않고 오류만 채워 돌려줌 (candidates 등은 빈 값)
    """
    return SelectionHandoff(request.company_id, request.work_date, errors=tuple(errors))


def _invalid(ref: str, message: str) -> InputIssue:
    return InputIssue(IssueCode.INVALID_REQUEST, message, ref)


def _check_request(request: SelectionRequest) -> list[InputIssue]:
    """
    요청 형식 확인 (값 자체는 메시지에 넣지 않고 항목 이름만 적음)
    """
    issues = []
    company_id = request.company_id
    if (
        not isinstance(company_id, str)
        or not company_id.strip()
        or company_id != company_id.strip()
    ):
        issues.append(
            _invalid(
                "company_id",
                "가맹점 식별자는 앞뒤 공백이 없는 빈 값이 아닌 문자열이어야 합니다.",
            )
        )

    work_date = request.work_date
    # datetime은 date의 하위 클래스라서 따로 걸러냄
    if not isinstance(work_date, date) or isinstance(work_date, datetime):
        issues.append(_invalid("work_date", "근무일은 날짜(date)여야 합니다."))

    excluded = request.excluded_driver_ids
    if not isinstance(excluded, frozenset) or not all(
        isinstance(d, str) and d for d in excluded
    ):
        issues.append(
            _invalid(
                "excluded_driver_ids",
                "제외 기사는 빈 값이 아닌 문자열 집합이어야 합니다.",
            )
        )

    targets = request.target_job_keys
    if targets is not None and (
        not isinstance(targets, frozenset)
        or not targets
        or not all(isinstance(k, JobKey) for k in targets)
    ):
        issues.append(
            _invalid(
                "target_job_keys",
                "재선별 대상은 비어 있지 않은 작업 키 집합이거나 None(전부)이어야 합니다.",
            )
        )
    return issues


def _is_naive(value: datetime) -> bool:
    return value.tzinfo is None or value.utcoffset() is None


async def _roster_ids(
    drivers: DriverRepository, request: SelectionRequest, inputs: SelectionInputs
) -> frozenset[str]:
    """
    제외 기사 중 그날 근무표에 없는 기사가 있을 때만 기사 명단(가맹점 소속 기사)의 id를 조회

    근무표에 없다는 것만으로는 오류가 아니라서(명단에는 있는 기사일 수 있음) 명단을 확인해야 하고,
    확인할 기사가 없으면 조회하지 않음
    """
    in_table = {a.driver_id for a in inputs.availability}
    if not request.excluded_driver_ids - in_table:
        return frozenset()
    roster = await drivers.list_drivers(request.company_id)
    return frozenset(d.driver_id for d in roster)


def _window_issues(
    request: SelectionRequest, inputs: SelectionInputs, rules: PlanningRules
) -> list[InputIssue]:
    """
    출근 가능한 기사의 근무 구간이 그 기사 shift의 기준 시간 범위(근무일 기준) 안에 드는지 확인

    - 구간이 하나라도 범위 밖이면 그 기사의 WINDOW_OUT_OF_SHIFT 1건 (자정을 넘는 구간도 범위 밖)
    - 근무 구간이 비어 있으면 기준 시간으로 채우므로 범위 안
    - 저장소의 구간 검사(시간대, 시작 < 종료, 시작일 = 근무일)와 겹치지 않게 범위만 확인
    """
    issues = []
    for row in inputs.availability:
        if not row.available or not row.work_windows:
            continue
        start, end = rules.shift_hours(row.shift)
        first = datetime.combine(request.work_date, start, KST)
        last = datetime.combine(request.work_date, end, KST)
        if any(w.start < first or w.end > last for w in row.work_windows):
            issues.append(
                InputIssue(
                    IssueCode.WINDOW_OUT_OF_SHIFT,
                    f"기사 {row.driver_id}의 근무 구간이 {row.shift} 기준 근무 시간"
                    f"({start:%H:%M}~{end:%H:%M}) 밖입니다.",
                    row.driver_id,
                )
            )
    return issues


def _check_inputs(
    request: SelectionRequest,
    inputs: SelectionInputs,
    roster_ids: frozenset[str],
    rules: PlanningRules,
) -> list[InputIssue]:
    """
    조회한 입력 확인 (저장소 구현과 무관하게 서비스에서 다시 검사)

    제외 기사는 기사 명단에도 그날 근무표에도 없는 id만 오류
    (명단에 있는데 그날 근무표 행이 없는 기사는 결근과 같아서 제외해도 오류가 아님)
    근무 구간이 shift 기준 시간 범위 밖인 기사는 WINDOW_OUT_OF_SHIFT
    """
    issues = []

    for job in inputs.jobs:
        if _is_naive(job.scheduled_at):
            issues.append(
                InputIssue(
                    IssueCode.NAIVE_TIME,
                    f"작업 {_key_text(job.key)}의 약속 시각에 시간대가 없습니다.",
                    _key_text(job.key),
                )
            )
    for c in inputs.confirmed:
        if _is_naive(c.interval.start) or _is_naive(c.interval.end):
            issues.append(
                InputIssue(
                    IssueCode.NAIVE_TIME,
                    f"기사 {c.driver_id}의 확정 일정 {_key_text(c.interval.job_key)}에 "
                    "시간대가 없는 시각이 있습니다.",
                    _key_text(c.interval.job_key),
                )
            )

    counts = Counter(job.key for job in inputs.jobs)
    for key, count in counts.items():
        if count > 1:
            issues.append(
                InputIssue(
                    IssueCode.DUPLICATE_JOB,
                    f"작업 {_key_text(key)}가 {count}번 있습니다.",
                    _key_text(key),
                )
            )

    availability_counts = Counter(a.driver_id for a in inputs.availability)
    for driver_id, count in sorted(availability_counts.items()):
        if count > 1:
            issues.append(
                InputIssue(
                    IssueCode.DUPLICATE_AVAILABILITY,
                    f"기사 {driver_id}의 {request.work_date} 근무표 행이 {count}번 있습니다.",
                    driver_id,
                )
            )

    for key in sorted((request.target_job_keys or frozenset()) - set(counts)):
        issues.append(
            InputIssue(
                IssueCode.UNKNOWN_TARGET_JOB,
                f"재선별 대상 {_key_text(key)}가 {request.work_date} 작업에 없습니다.",
                _key_text(key),
            )
        )

    known = {a.driver_id for a in inputs.availability} | roster_ids
    for driver_id in sorted(request.excluded_driver_ids - known):
        issues.append(
            InputIssue(
                IssueCode.UNKNOWN_EXCLUDED_DRIVER,
                f"제외 기사 {driver_id}가 기사 명단과 {request.work_date} 근무표에 없습니다.",
                driver_id,
            )
        )
    issues.extend(_window_issues(request, inputs, rules))
    return issues


async def run_selection(
    request: SelectionRequest,
    drivers: DriverRepository,
    assignments: AssignmentRepository,
    jobs: DriverJobRepository,
    rules: PlanningRules | None = None,
) -> SelectionHandoff:
    """
    가능 기사 선별을 실행해 배치 추천에 넘길 데이터를 만듦

    - 입력 오류(요청, 저장소, 입력 값)는 예외가 아니라 errors로 돌려주며 이때는 선별하지 않음
    - 저장소가 ValueError / FileNotFoundError를 내면 STORE_ERROR (그 밖의 예외는 그대로 나감)
      메시지는 저장소 예외 문자열 그대로라서 저장소 구현은 메시지에 식별자만 담아야 함 (domain/ports.py 계약)
    - target_job_keys가 있으면 그 작업만 선별(재선별), None이면 그날 작업 전부
    - 확정 일정은 간격 판정에 쓰되, 선별하는 작업 자신의 활성 배정은 뺌 (지금 맡은 기사도 후보에 남기기 위해)
      전체 선별이든 재선별이든 같고, 선별하지 않는 다른 작업의 확정 일정은 그대로 씀
    - 제외 기사는 기사 명단에도 근무표에도 없는 id만 UNKNOWN_EXCLUDED_DRIVER
    - 출근 가능한 기사의 근무 구간이 그 기사 shift의 기준 시간 범위 밖이면 WINDOW_OUT_OF_SHIFT (선별하지 않음)
    - rules를 주지 않으면 기본 기준값(PlanningRules())
    """
    request_errors = _check_request(request)
    if request_errors:
        return _failed(request, request_errors)

    rules = rules or PlanningRules()
    try:
        inputs = await load_selection_inputs(
            drivers,
            assignments,
            jobs,
            request.company_id,
            request.work_date,
            request.excluded_driver_ids,
        )
        roster_ids = await _roster_ids(drivers, request, inputs)
    except (ValueError, FileNotFoundError) as error:
        return _failed(request, [InputIssue(IssueCode.STORE_ERROR, str(error))])

    input_errors = _check_inputs(request, inputs, roster_ids, rules)
    if input_errors:
        return _failed(request, input_errors)

    targets = request.target_job_keys
    if targets is None:
        day_jobs = inputs.jobs
    else:
        day_jobs = tuple(job for job in inputs.jobs if job.key in targets)
    # 선별하는 작업 자신의 활성 배정은 간격 판정에서 뺌 (전체 선별도 마찬가지)
    # 지금 맡은 기사도 그 작업의 후보에 남기기 위해서이며, 다른 작업의 확정 일정은 그대로 씀
    selecting = {job.key for job in day_jobs}
    confirmed = tuple(
        c for c in inputs.confirmed if c.interval.job_key not in selecting
    )
    result = select_candidates(
        day_jobs,
        inputs.availability,
        rules,
        confirmed,
        inputs.excluded_driver_ids,
    )
    return SelectionHandoff(
        company_id=request.company_id,
        work_date=request.work_date,
        candidates=result.candidates,
        available_count=result.available_count,
        unassignable_keys=result.unassignable_keys,
        availability=inputs.availability,
        excluded_driver_ids=inputs.excluded_driver_ids,
        jobs=day_jobs,
        confirmed=confirmed,
    )
