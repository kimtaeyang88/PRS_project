"""
<남은 작업 구분 규칙>
- 전체 예약(jobs)과 기존 배정 기록(assignments)을 비교해서 아직 기사를 정해야 할 작업과 이미 확정되어 기사가 묶여 있는 일정을 나눠주는 도메인 서비스

1. RemainingWork
    - 남은 작업과 확정된 기사 일정
2. find_remaining_work
    - 남은 작업 구분
"""

from collections.abc import Sequence
from dataclasses import dataclass

from ..assignment import Assignment
from ..driver import ConfirmedAssignment
from ..job import DriverJob


@dataclass(frozen=True)
class RemainingWork :
    """
    남은 작업과 확정된 기사 일정
    """

    jobs : tuple[DriverJob, ...]                 # 아직 기사를 정해야 하는 작업
    confirmed : tuple[ConfirmedAssignment, ...]  # 이미 확정된 기사 일정


# 남은 작업 구분
def find_remaining_work(
        jobs : Sequence[DriverJob],
        assignments : Sequence[Assignment]) -> RemainingWork :
    """
    이미 배정된 작업을 제외하고 남은 작업 구분

    - 배정된 작업은 다시 추천하지 않고 기사 일정으로만 사용
    - 해제된 배정의 작업은 남은 작업에 다시 포함
    """
    confirmed = tuple(a.detail for a in assignments if a.is_active)
    assigned_keys = {c.interval.job_key for c in confirmed}
    remaining = tuple(j for j in jobs if j.key not in assigned_keys)
    return RemainingWork(remaining, confirmed)
