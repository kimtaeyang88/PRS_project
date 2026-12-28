"""
<배정 Entity 정의>

관리자가 승인한 배정 1건과 상태 변경 규칙

1. InvalidStatusChange
    - 허용되지 않는 상태 변경 오류
2. AssignmentConflict
    - 같은 작업이 이미 배정된 경우의 오류
3. Assignment (Entity)
    - 관리자가 승인한 배정 1건 (상태가 바뀜)
"""

from dataclasses import dataclass

from .driver import ConfirmedAssignment
from .enums import AssignmentStatus


class InvalidStatusChange(Exception) :
    """
    허용되지 않는 상태 변경 오류
    """


class AssignmentConflict(Exception) :
    """
    같은 작업이 이미 배정된 경우의 오류
    """


@dataclass(eq=False)
class Assignment :
    """
    관리자가 승인한 배정 1건

    - 대기 → 완료
    - 대기 / 완료 → 해제
    - 해제된 배정은 다시 바꿀 수 없음 (새 배정을 만들어야 함)
    """

    assignment_id : str                                    # 배정 식별자
    detail : ConfirmedAssignment                           # 기사, 터미널, 시간
    assigned_by : str                                      # 배정한 관리자 식별자
    status : AssignmentStatus = AssignmentStatus.PENDING   # 배정 상태 (기본 : 대기)


    @property
    def is_active(self) -> bool :
        """
        기사가 실제로 묶여 있는 배정인지 확인 (해제된 배정은 제외)
        """
        return self.status is not AssignmentStatus.RELEASED


    def complete(self) -> None :
        """
        배정 완료 처리 (대기 상태에서만 가능)
        """
        if self.status is not AssignmentStatus.PENDING :
            raise InvalidStatusChange("대기 중인 배정만 완료할 수 있습니다.")
        self.status = AssignmentStatus.COMPLETED


    def release(self) -> None :
        """
        배정 해제 처리 (이미 해제된 배정은 불가)
        """
        if not self.is_active :
            raise InvalidStatusChange("이미 해제된 배정입니다.")
        self.status = AssignmentStatus.RELEASED


    def __eq__(self, other : object) -> bool :
        return (
            isinstance(other, Assignment)
            and self.assignment_id == other.assignment_id
        )


    def __hash__(self) -> int :
        return hash(self.assignment_id)
