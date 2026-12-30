"""
<StrEnum 정의>

1. Leg(입고 INTAKE / 출고 RELEASE)
2. Terminal(T1 / T2)
3. Handover(대면 / 비대면)
4. Shift(종일 / 오전 / 오후)
5. AssignReason(배치 추천 이유)
6. AssignmentStatus(배정 대기 / 완료 / 해제)
7. Transport(기사의 이동 수단)
8. Traffic(도로 상황)
"""

from enum import StrEnum


class Leg(StrEnum):
    INTAKE = "INTAKE"  # 입고 : 고객 차량을 받으러 간다
    RELEASE = "RELEASE"  # 출고 : 고객 차량을 가져다준다


class Terminal(StrEnum):
    T1 = "T1"
    T2 = "T2"


class Handover(StrEnum):
    FACE_TO_FACE = "FACE_TO_FACE"  # 대면 (기본)
    CONTACTLESS = "CONTACTLESS"  # 비대면 (단기주차장)


class Shift(StrEnum):
    ALL_DAY = "ALL_DAY"  # 종일
    MORNING = "MORNING"  # 오전
    AFTERNOON = "AFTERNOON"  # 오후


# 왜 이 기사를 추천했는지 사유를 정의
class AssignReason(StrEnum):
    ONLY_CANDIDATE = "ONLY_CANDIDATE"  # 갈 수 있는 기사가 1명뿐
    FEWEST_JOBS = "FEWEST_JOBS"  # 당일 배정 건수가 가장 적음
    WIDEST_GAP = "WIDEST_GAP"  # 배정 수는 같고 앞뒤 일정 여유가 가장 김
    LIST_ORDER = "LIST_ORDER"  # 위 조건이 모두 같아 목록 순서로 선택
    AI_ADJUSTED = "AI_ADJUSTED"  # AI가 규칙 추천을 조정
    MANAGER_SELECTED = "MANAGER_SELECTED"  # 관리자가 직접 선택


class AssignmentStatus(StrEnum):
    PENDING = "PENDING"  # 배정 대기 : 관리자 승인 후 저장된 상태
    COMPLETED = "COMPLETED"  # 배정 완료 : 기사에게 전달까지 끝난 상태
    RELEASED = "RELEASED"  # 해제 : 다른 기사로 바뀌거나 취소된 상태


# 기사가 무엇을 타고 이동하는가
class Transport(StrEnum):
    SHUTTLE = "SHUTTLE"  # 공항 셔틀
    COMPANY_CAR = "COMPANY_CAR"  # 회사 차량


# 길이 막히는가
class Traffic(StrEnum):
    NORMAL = "NORMAL"  # 평소
    CONGESTED = "CONGESTED"  # 막힐 때
