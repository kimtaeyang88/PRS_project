"""
<저장소 요청 목록(포트) 정의>

도메인에 필요한 저장·조회 기능의 이름과 형식만 정의
실제로 DB에서 읽고 쓰는 코드는 infrastructure에서 구현
모든 기능은 가맹점 식별자(company_id)를 받아 그 가맹점의 정보만 다룸

저장소 구현의 오류 계약 (DriverRepository / AssignmentRepository / DriverJobRepository 구현 모두 같음)
    - 읽을 수 없는 값이나 파일을 만나면 ValueError / FileNotFoundError를 냄
      (가능 기사 선별 서비스는 이 둘만 STORE_ERROR로 바꿔 돌려주고, 다른 예외는 그대로 나감)
    - 서비스가 예외 메시지(str(error))를 STORE_ERROR 메시지에 그대로 담아 배치 추천까지 넘기므로
      두 예외의 메시지에는 개인정보(이름, 전화번호 등)와 파일 경로를 담지 않고 식별자(파일 이름, 열 이름, 행 id)만 담음

1. DriverRepository
    - 기사 정보와 근무표
2. AssignmentRepository
    - 승인된 배정
3. DriverJobRepository
    - 배정할 입고 / 출고 작업
"""

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from .assignment import Assignment
from .driver import Driver, DriverAvailability
from .job import DriverJob


class DriverRepository(Protocol):
    """
    기사 정보와 근무표 저장소
    """

    async def list_drivers(self, company_id: str) -> list[Driver]:
        """
        가맹점의 전체 기사 목록 조회
        """
        ...

    async def add_drivers(self, company_id: str, drivers: Sequence[Driver]) -> None:
        """
        가맹점에 기사 등록 (번호가 같은 기사가 있으면 그대로 둠)
        """
        ...

    async def list_availability(
        self, company_id: str, work_date: date
    ) -> list[DriverAvailability]:
        """
        해당 날짜의 근무표 조회
        """
        ...

    async def save_availability(
        self,
        company_id: str,
        work_date: date,
        availability: Sequence[DriverAvailability],
    ) -> None:
        """
        해당 날짜의 근무표 저장 (이미 있으면 새 내용으로 교체)
        """
        ...


class AssignmentRepository(Protocol):
    """
    승인된 배정 저장소
    """

    async def list_by_date(self, company_id: str, work_date: date) -> list[Assignment]:
        """
        해당 날짜의 배정 조회 (해제된 배정 포함)
        """
        ...

    async def save_all(
        self, company_id: str, work_date: date, assignments: Sequence[Assignment]
    ) -> None:
        """
        해당 날짜의 배정 여러 건 저장

        - 번호가 같으면 수정하고, 하나라도 실패하면 모두 저장하지 않음
        - 해제되지 않은 배정이 같은 작업에 이미 있으면 AssignmentConflict 발생
        """
        ...


class DriverJobRepository(Protocol):
    """
    배정할 입고 / 출고 작업 저장소

    읽을 수 없는 값이나 파일이면 ValueError / FileNotFoundError (메시지에는 식별자만, 개인정보·경로 금지)
    """

    async def list_jobs(self, company_id: str, work_date: date) -> list[DriverJob]:
        """
        해당 날짜에 기사가 필요한 작업 조회
        """
        ...
