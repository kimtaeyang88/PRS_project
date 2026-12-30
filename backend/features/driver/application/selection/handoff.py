"""
<가능 기사 선별 요청 / 입력 오류 / 배치 추천 넘김 데이터 정의>

병합 때 배치 추천에 제안할 넘김 형식, 공통 entity 합의 전 임시
공통 파일(features/driver/domain/)은 고치지 않고 가능 기사 선별 안에서만 정의하며, 합의 결과에 맞춰 이 파일을 바꾼다

요청에는 식별자(가맹점, 날짜, 제외 기사, 재선별 대상)만 담고 실제 입력은 가능 기사 선별이 저장소에서 다시 조회
입력 오류는 예외 대신 넘김 데이터의 errors로 돌려줌 (오류가 있으면 선별하지 않음)

1. IssueCode
    - 입력 오류 종류
2. SelectionRequest
    - 가능 기사 선별 실행 요청 (식별자만)
3. InputIssue
    - 입력 오류 1건 (메시지에는 개인정보 없이 식별자만)
4. SelectionHandoff
    - 배치 추천에 넘길 선별 결과 (후보, 근무표, 오류)
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.job import DriverJob, JobKey
from features.driver.domain.service.selection import JobCandidates


class IssueCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"  # 요청 형식 오류 (가맹점 식별자 / 날짜 / 제외 기사 / 재선별 대상)
    STORE_ERROR = "STORE_ERROR"  # 저장소가 읽을 수 없는 값이나 파일을 만남
    NAIVE_TIME = "NAIVE_TIME"  # 시간대가 없는 시각 (작업 약속 시각, 확정 일정 시각)
    DUPLICATE_JOB = "DUPLICATE_JOB"  # 같은 작업 키가 두 번 이상 있음
    DUPLICATE_AVAILABILITY = (
        "DUPLICATE_AVAILABILITY"  # 같은 기사의 근무표 행이 두 번 이상 있음
    )
    UNKNOWN_TARGET_JOB = "UNKNOWN_TARGET_JOB"  # 재선별 대상이 그날 작업에 없음
    UNKNOWN_EXCLUDED_DRIVER = "UNKNOWN_EXCLUDED_DRIVER"  # 제외 기사가 명단에도 없음
    # 출근 가능한 기사의 근무 구간이 그 기사 근무 시간대(shift)의 기준 시간 범위 밖임
    WINDOW_OUT_OF_SHIFT = "WINDOW_OUT_OF_SHIFT"


@dataclass(frozen=True)
class SelectionRequest:
    """
    가능 기사 선별 실행 요청 (상태에는 식별자만 두고 입력은 저장소에서 다시 조회)
    """

    company_id: str  # 가맹점 식별자
    work_date: date  # 근무일
    excluded_driver_ids: frozenset[str] = frozenset()  # 제외할 기사 (당일 결원)
    # 당일 일부만 다시 선별할 작업 (None이면 그날 작업 전부)
    target_job_keys: frozenset[JobKey] | None = None

    def __post_init__(self) -> None:
        # set은 해시할 수 없어 요청을 해시할 때 실패하므로 frozenset으로 바꿈 (그 밖의 형식은 검증에서 거부)
        for name in ("excluded_driver_ids", "target_job_keys"):
            value = getattr(self, name)
            if isinstance(value, set):
                object.__setattr__(self, name, frozenset(value))


@dataclass(frozen=True)
class InputIssue:
    """
    입력 오류 1건
    """

    code: IssueCode  # 오류 종류
    message: str  # 설명 (전화번호 / 이름 등 개인정보 없이 식별자만)
    ref: str | None = None  # 문제가 된 식별자 (작업 키 "R01:INTAKE", 기사 식별자 등)


@dataclass(frozen=True)
class SelectionHandoff:
    """
    배치 추천에 넘길 선별 결과

    - errors가 비어 있을 때만 선별한 결과 (오류가 있으면 candidates 등은 빈 값)
    - availability는 조회 후 결근 처리까지 끝난 근무표 (근무 구간 포함)
    - jobs·confirmed는 선별에 쓴 작업과 확정 일정이라 받는 쪽이 같은 기준으로 이어서 판정할 수 있음
    - availability의 shift는 참고용: 근무 구간이 있는 기사의 가능 여부는 구간으로만 판정했으므로
      shift와 근무 구간이 다를 수 있음 (예: shift는 오전인데 구간은 오후)
      배치 추천의 공통 배정 코드는 shift만 보므로 이 차이가 배정 추천 결과에 나타날 수 있음 (알려진 차이,
      tests/features/driver/domain/test_common_recompute_gap.py에서 xfail로 표시)
    """

    company_id: str  # 가맹점 식별자
    work_date: date  # 근무일
    candidates: tuple[JobCandidates, ...] = ()  # 예약별 가능 기사
    available_count: int = 0  # 출근 가능한 기사 수
    unassignable_keys: tuple[JobKey, ...] = ()  # 가능한 기사가 없어 관리자가 정할 작업
    availability: tuple[DriverAvailability, ...] = ()  # 기사 근무표 (근무 구간 포함)
    excluded_driver_ids: frozenset[str] = frozenset()  # 제외한 기사
    errors: tuple[InputIssue, ...] = ()  # 입력 오류
    # 선별한 작업 전부 (가능 기사가 0명인 작업 포함, 재선별이면 대상 작업만 → candidates와 같은 범위)
    jobs: tuple[DriverJob, ...] = ()
    # 간격 판정에 실제로 쓴 확정 일정 (선별하는 작업 자신의 활성 배정은 뺀 것)
    confirmed: tuple[ConfirmedAssignment, ...] = ()

    @property
    def ok(self) -> bool:
        """
        입력 오류 없이 선별했는지 확인
        """
        return not self.errors
