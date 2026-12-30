from unittest import TestCase

from features.driver.domain.enums import Leg
from features.driver.domain.job import JobKey
from features.driver.domain.service.assignment import AssignmentPlan
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    restore_tuples,
)


class RestoreTuplesTest(TestCase):
    def test_목록은_튜플이_되고_안쪽도_바뀐다(self):
        self.assertEqual(restore_tuples([1, [2, 3]]), (1, (2, 3)))

    def test_튜플과_그_밖의_값은_그대로다(self):
        self.assertEqual(restore_tuples((1, 2)), (1, 2))
        self.assertEqual(restore_tuples("a"), "a")
        self.assertIsNone(restore_tuples(None))

    def test_dataclass_안의_목록도_튜플이_된다(self):
        key = JobKey("A", Leg.INTAKE)
        plan = AssignmentPlan(recommendations=[], unassigned_keys=[key])  # type: ignore[arg-type]
        restored = restore_tuples(plan)
        self.assertEqual(restored.unassigned_keys, (key,))
        self.assertIsInstance(restored.unassigned_keys, tuple)
