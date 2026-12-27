"""
<저장소 요청 목록(포트) 정의>

도메인에 필요한 저장·조회 기능의 이름과 형식만 정의
실제로 DB에서 읽고 쓰는 코드는 infrastructure에서 구현

1. DriverRepository
    - 기사 정보와 근무표
2. AssignmentRepository
    - 승인된 배정
"""

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from .assignment import Assignment
from .driver import Driver, DriverAvailability


class DriverRepository(Protocol) :
    """
    기사 정보와 근무표 저장소
    """

    async def list_drivers(self) -> list[Driver] :
        """
        전체 기사 목록 조회
        """
        ...


    async def add_drivers(self, drivers : Sequence[Driver]) -> None :
        """
        기사 등록 (번호가 같은 기사가 있으면 그대로 둠)
        """
        ...


    async def list_availability(self, work_date : date) -> list[DriverAvailability] :
        """
        해당 날짜의 근무표 조회
        """
        ...


    async def save_availability(
            self,
            work_date : date,
            availability : Sequence[DriverAvailability]) -> None :
        """
        해당 날짜의 근무표 저장 (이미 있으면 새 내용으로 교체)
        """
        ...


class AssignmentRepository(Protocol) :
    """
    승인된 배정 저장소
    """

    async def list_by_date(self, work_date : date) -> list[Assignment] :
        """
        해당 날짜의 배정 조회 (해제된 배정 포함)
        """
        ...


    async def save_all(
            self,
            work_date : date,
            assignments : Sequence[Assignment]) -> None :
        """
        해당 날짜의 배정 여러 건 저장

        - 번호가 같으면 수정하고, 하나라도 실패하면 모두 저장하지 않음
        - 해제되지 않은 배정이 같은 작업에 이미 있으면 AssignmentConflict 발생
        """
        ...
