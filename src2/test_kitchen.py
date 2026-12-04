"""Benchmark tests: Kitchen schedules must be valid, fast, and short."""

import unittest

from chefs import make_default_chefs
from kitchen import Kitchen
from schedule_cases import get_benchmark_cases
from simulator import simulate


class TestKitchenBenchmarks(unittest.TestCase):
    def test_benchmark_cases(self) -> None:
        kitchen = Kitchen(make_default_chefs())
        for case in get_benchmark_cases():
            with self.subTest(case=case.name):
                result, _ = simulate(case.recipe_ids, kitchen)
                self.assertTrue(result.completed)
                self.assertLessEqual(result.makespan, case.max_makespan)
                self.assertLessEqual(result.solve_seconds, case.max_seconds)


if __name__ == "__main__":
    unittest.main(verbosity=2)
