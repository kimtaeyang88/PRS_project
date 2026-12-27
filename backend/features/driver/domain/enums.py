"""
<StrEnum 정의>

1. Leg(입고 INTAKE / 출고 RELEASE)
2. Terminal(T1 / T2)
3. Handover(대면 / 비대면)
4. Shift(종일 / 오전 / 오후)
"""

from enum import StrEnum

class Leg(StrEnum) :
    INTAKE = "INTAKE"    # 입고 : 고객 차량을 받으러 간다
    RELEASE = "RELEASE"  # 출고 : 고객 차량을 가져다준다


class Terminal(StrEnum) :
    T1 = "T1"
    T2 = "T2"


class Handover(StrEnum) :
    FACE_TO_FACE = "FACE_TO_FACE"  # 대면 (기본)
    CONTACTLESS = "CONTACTLESS"    # 비대면 (단기주차장)


class Shift(StrEnum) :
    ALL_DAY = "ALL_DAY"            # 종일
    MORNING = "MORNING"            # 오전
    AFTERNOON = "AFTERNOON"        # 오후
