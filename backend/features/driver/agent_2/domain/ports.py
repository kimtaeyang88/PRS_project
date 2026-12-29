"""
<agent 2 저장소 요청 목록(포트) 정의>

공통 domain/ports.py에 없는 agent 2 전용 조회 기능의 이름과 형식만 정의
구현은 infrastructure에서 한다
모든 기능은 가맹점 식별자(company_id)를 받아 그 가맹점의 정보만 다룸

저장소 구현의 오류 계약 (공통 DriverRepository / AssignmentRepository 구현도 같음)
    - 읽을 수 없는 값이나 파일을 만나면 ValueError / FileNotFoundError를 냄
      (agent 2 서비스는 이 둘만 STORE_ERROR로 바꿔 돌려주고, 다른 예외는 그대로 나감)
    - 서비스가 예외 메시지(str(error))를 STORE_ERROR 메시지에 그대로 담아 agent 3까지 넘기므로
      두 예외의 메시지에는 개인정보(이름, 전화번호 등)와 파일 경로를 담지 않고 식별자(파일 이름, 열 이름, 행 id)만 담음

1. DriverJobRepository
    - 배정할 입고 / 출고 작업
"""

from datetime import date
from typing import Protocol

from features.driver.agent_2.domain.entities import DriverJob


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
