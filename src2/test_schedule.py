"""Tests for Kitchen.schedule().

    python src2/test_schedule.py                       # everything
    python src2/test_schedule.py TestValidity          # one group
    python src2/test_schedule.py TestHardTargets -v    # one group, verbose

Groups:
  1. TestValidity     - schedule obeys every kitchen rule, every dish finishes
  2. TestSolveTime    - schedule() returns within MAX_SOLVE_SECONDS
  3. TestMediumTargets / TestHardTargets
                      - all dishes finished by a target makespan (seconds)
  4. TestLargeCases   - 30..500 dishes: valid, fast, and not far from target

Targets are the best makespans known for each case. When target == lower
bound, the target is provably optimal.
"""

import random
import time
import unittest

from chefs import Chef, ChefId, make_chef, make_default_chefs
from dish import DishStatus
from kitchen import Kitchen
from order import Order
from recipes import RecipeId
from schedule import Schedule
from simulator import SimulationError, Simulator, make_order

MAX_SOLVE_SECONDS = 10.0

B, S, P = RecipeId.BURGER, RecipeId.SALAD, RecipeId.PASTA
ALICE = make_chef(ChefId.ALICE)
BOB = make_chef(ChefId.BOB)
CAROL = make_chef(ChefId.CAROL)
ALL = [ALICE, BOB, CAROL]


def rand_recipes(seed: int, n: int, weights=(1, 1, 1)) -> tuple[RecipeId, ...]:
    rng = random.Random(seed)
    return tuple(rng.choices([B, S, P], weights=weights, k=n))


# ---------------------------------------------------------------------------
# Independent validity checker (does not rely on the simulator)
# ---------------------------------------------------------------------------
def check_schedule(order: Order, chefs: list[Chef], schedule: Schedule) -> list[str]:
    """Return a list of rule violations (empty list == valid)."""
    errors = []
    dish_ids = {id(d) for d in order.dishes}
    chef_ids = {c.id for c in chefs}
    by_step = {}
    for e in schedule.entries:
        if id(e.dish) not in dish_ids:
            errors.append(f"dish {e.dish.id}: not an object from order.dishes")
            continue
        if e.chef.id not in chef_ids:
            errors.append(f"chef {e.chef.name} is not in this kitchen")
        steps = e.dish.recipe.ordered_steps
        if not 0 <= e.step_index < len(steps):
            errors.append(f"dish {e.dish.id}: bad step_index {e.step_index}")
            continue
        station, base = steps[e.step_index]
        if e.station != station:
            errors.append(f"dish {e.dish.id} step {e.step_index}: station {e.station} != {station}")
        if e.start < 0:
            errors.append(f"dish {e.dish.id} step {e.step_index}: negative start")
        want = e.chef.time_for_step(station, base)
        if e.end - e.start != want:
            errors.append(
                f"dish {e.dish.id} step {e.step_index}: {e.chef.name} needs {want}s, "
                f"got {e.end - e.start}s"
            )
        key = (id(e.dish), e.step_index)
        if key in by_step:
            errors.append(f"dish {e.dish.id} step {e.step_index}: scheduled twice")
        by_step[key] = e

    for d in order.dishes:
        prev_end = 0
        for i in range(len(d.recipe.ordered_steps)):
            e = by_step.get((id(d), i))
            if e is None:
                errors.append(f"dish {d.id} ({d.recipe.name}) step {i}: never scheduled")
                break
            if e.start < prev_end:
                errors.append(f"dish {d.id} step {i}: starts at {e.start} before step {i - 1} ends at {prev_end}")
            prev_end = e.end

    def overlaps(groups: dict, what: str) -> None:
        for key, items in groups.items():
            items.sort(key=lambda e: e.start)
            for a, b in zip(items, items[1:]):
                if b.start < a.end:
                    errors.append(
                        f"{what} {key}: dish {a.dish.id} [{a.start},{a.end}) overlaps "
                        f"dish {b.dish.id} [{b.start},{b.end})"
                    )

    chef_groups: dict = {}
    station_groups: dict = {}
    for e in schedule.entries:
        chef_groups.setdefault(e.chef.name, []).append(e)
        station_groups.setdefault(e.station.value, []).append(e)
    overlaps(chef_groups, "chef")
    overlaps(station_groups, "station")
    return errors


class KitchenTestCase(unittest.TestCase):
    def solve(self, recipes, chefs=None) -> tuple[Order, Schedule, float]:
        chefs = chefs if chefs is not None else make_default_chefs()
        order = make_order(recipes)
        t0 = time.perf_counter()
        schedule = Kitchen(chefs).schedule(order)
        elapsed = time.perf_counter() - t0
        return order, schedule, elapsed

    def assert_valid(self, recipes, chefs=None) -> tuple[Schedule, float]:
        chefs = chefs if chefs is not None else make_default_chefs()
        order, schedule, elapsed = self.solve(recipes, chefs)
        errors = check_schedule(order, chefs, schedule)
        if errors:
            shown = "\n  ".join(errors[:10])
            more = f"\n  ... and {len(errors) - 10} more" if len(errors) > 10 else ""
            self.fail(f"{len(errors)} rule violation(s):\n  {shown}{more}")
        try:
            makespan = Simulator(order, chefs, schedule).run()
        except SimulationError as exc:
            self.fail(f"simulator rejected schedule: {exc}")
        self.assertTrue(order.is_complete(), "not every dish is DONE after simulation")
        self.assertEqual(makespan, schedule.makespan)
        return schedule, elapsed

    def assert_target(self, recipes, chefs, target: int) -> None:
        schedule, elapsed = self.assert_valid(recipes, chefs)
        self.assertLess(elapsed, MAX_SOLVE_SECONDS, f"solve took {elapsed:.2f}s")
        self.assertLessEqual(
            schedule.makespan, target,
            f"makespan {schedule.makespan}s > target {target}s "
            f"(+{schedule.makespan - target}s)",
        )


# ---------------------------------------------------------------------------
# 1. Validity
# ---------------------------------------------------------------------------
class TestValidity(KitchenTestCase):
    def test_empty_order(self) -> None:
        order, schedule, _ = self.solve(())
        self.assertEqual(schedule.entries, [])
        self.assertEqual(schedule.makespan, 0)

    def test_single_dishes_use_best_chef(self) -> None:
        # Carol preps fast, Bob chops fast, Alice grills fast.
        for recipe, best in [(B, 60), (S, 45), (P, 90)]:
            with self.subTest(recipe=recipe.name):
                schedule, _ = self.assert_valid((recipe,))
                self.assertEqual(schedule.makespan, best)

    def test_every_step_scheduled_exactly_once(self) -> None:
        recipes = (P, B, S, P, B, S, P)
        schedule, _ = self.assert_valid(recipes)
        self.assertEqual(len(schedule.entries), sum(3 if r == P else 2 for r in recipes))

    def test_same_recipe_many_times(self) -> None:
        for recipe in (B, S, P):
            with self.subTest(recipe=recipe.name):
                self.assert_valid((recipe,) * 7)

    def test_mixed_orders(self) -> None:
        for seed in range(5):
            with self.subTest(seed=seed):
                self.assert_valid(rand_recipes(seed, 8))

    def test_chef_subsets(self) -> None:
        for chefs in ([ALICE], [BOB], [CAROL], [ALICE, BOB], [BOB, CAROL], [ALICE, CAROL]):
            with self.subTest(chefs=[c.name for c in chefs]):
                self.assert_valid((B, S, P, P), chefs)

    def test_chef_order_does_not_matter(self) -> None:
        a, _ = self.assert_valid((B, S, P, B, S), [ALICE, BOB, CAROL])
        b, _ = self.assert_valid((B, S, P, B, S), [CAROL, BOB, ALICE])
        self.assertEqual(a.makespan, b.makespan)

    def test_schedule_twice_same_order(self) -> None:
        chefs = make_default_chefs()
        kitchen = Kitchen(chefs)
        order = make_order((P, B, S))
        first = kitchen.schedule(order)
        Simulator(order, chefs, first).run()  # leaves dishes DONE
        second = kitchen.schedule(order)
        self.assertEqual(check_schedule(order, chefs, second), [])
        Simulator(order, chefs, second).run()
        self.assertTrue(order.is_complete())


# ---------------------------------------------------------------------------
# 2. Solve time
# ---------------------------------------------------------------------------
class TestSolveTime(KitchenTestCase):
    def test_medium_orders_are_fast(self) -> None:
        for seed in range(10):
            with self.subTest(seed=seed):
                _, elapsed = self.assert_valid(rand_recipes(100 + seed, 10))
                self.assertLess(elapsed, MAX_SOLVE_SECONDS, f"{elapsed:.2f}s")


# ---------------------------------------------------------------------------
# 3. Makespan targets
#    (name, recipes, chefs, target_seconds, lower_bound)
# ---------------------------------------------------------------------------
MEDIUM_CASES = [
    ("pasta_burger_6", (P, B, P, B, P, B), ALL, 285, 285),
    ("salad_pasta_6", (S, P, S, P, S, P), ALL, 195, 195),
    ("pasta_8", (P,) * 8, ALL, 405, 405),
    ("mixed_9", (B, S, P, P, S, B, P, B, S), ALL, 315, 285),
    ("two_chefs_AB_6", (B, S, P, B, S, P), [ALICE, BOB], 315, 300),
    ("two_chefs_BC_6", (B, S, P, B, S, P), [BOB, CAROL], 555, 555),
    ("two_chefs_AC_5", (B, S, P, P, B), [ALICE, CAROL], 285, 285),
    ("solo_carol_6", (B, S, P, B, S, P), [CAROL], 990, 990),
]

HARD_CASES = [
    ("grill_10", (B, P, B, P, B, P, B, P, B, S), ALL, 435, 420),
    ("chop_10", (S, P, S, P, S, P, S, P, S, B), ALL, 285, 285),
    ("mixed_12", (B, B, S, B, S, S, B, S, B, S, B, B), ALL, 330, 330),
    ("mixed_14", (S, P, B, B, S, P, S, S, P, B, P, B, B, B), ALL, 495, 465),
    ("two_chefs_10", (B, P, B, S, S, S, S, B, B, B), [ALICE, BOB], 480, 480),
    ("benchmark_mixed_8", (B, S, P, B, S, P, B, P), ALL, 300, 285),
    ("benchmark_grill_8", (B, B, P, P, B, P, B, S), ALL, 345, 330),  # stretch: 330
]


class TestMediumTargets(KitchenTestCase):
    def test_cases(self) -> None:
        for name, recipes, chefs, target, _ in MEDIUM_CASES:
            with self.subTest(case=name):
                self.assert_target(recipes, chefs, target)


class TestHardTargets(KitchenTestCase):
    def test_cases(self) -> None:
        for name, recipes, chefs, target, _ in HARD_CASES:
            with self.subTest(case=name):
                self.assert_target(recipes, chefs, target)


# ---------------------------------------------------------------------------
# 4. Large cases: mostly about runtime, with a ~3% quality slack
# ---------------------------------------------------------------------------
LARGE_CASES = [
    ("large_30", rand_recipes(1, 30), ALL, 975),
    ("large_60", rand_recipes(2, 60), ALL, 1905),
    ("large_100", rand_recipes(3, 100), ALL, 3255),
    ("large_grill_80", rand_recipes(4, 80, (3, 1, 2)), ALL, 3165),
    ("large_two_chefs_60", rand_recipes(5, 60), [ALICE, BOB], 3525),
    ("large_200", rand_recipes(6, 200), ALL, 6315),
    ("stress_500", rand_recipes(7, 500), ALL, 15765),
]


class TestLargeCases(KitchenTestCase):
    def test_cases(self) -> None:
        for name, recipes, chefs, target in LARGE_CASES:
            with self.subTest(case=name):
                schedule, elapsed = self.assert_valid(recipes, chefs)
                print(f"\n    {name:<20} makespan={schedule.makespan:<6} "
                      f"target={target:<6} solve={elapsed:.2f}s", end="")
                self.assertLess(elapsed, MAX_SOLVE_SECONDS, f"solve took {elapsed:.2f}s")
                self.assertLessEqual(schedule.makespan, target)


if __name__ == "__main__":
    unittest.main(verbosity=2)
