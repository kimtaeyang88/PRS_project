"""
<agent 2 저장소 요청 목록(포트) 정의>

공통 domain/ports.py에 없는 agent 2 전용 조회 기능의 이름과 형식만 정의
구현은 infrastructure에서 한다
모든 기능은 가맹점 식별자(company_id)를 받아 그 가맹점의 정보만 다룸

1. DriverJobRepository
    - 배정할 입고 / 출고 작업
"""

from datetime import date
from typing import Protocol

from features.driver.agent_2.domain.entities import DriverJob


class DriverJobRepository(Protocol):
    """
    배정할 입고 / 출고 작업 저장소
    """

    async def list_jobs(self, company_id: str, work_date: date) -> list[DriverJob]:
        """
        해당 날짜에 기사가 필요한 작업 조회
        """
        ...
