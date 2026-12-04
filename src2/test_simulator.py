"""Tests that the simulator executes valid schedules and rejects invalid ones."""

import unittest

from chefs import ChefId, make_chef, make_default_chefs
from dish import DishStatus
from recipes import RecipeId
from schedule import Schedule, ScheduleEntry
from simulator import SimulationError, Simulator, make_order
from station import Station

ALICE = make_chef(ChefId.ALICE)
BOB = make_chef(ChefId.BOB)
CAROL = make_chef(ChefId.CAROL)


def entry(dish, step, chef, start) -> ScheduleEntry:
    station, base = dish.recipe.ordered_steps[step]
    return ScheduleEntry(dish, step, station, chef, start, start + chef.time_for_step(station, base))


class TestSimulator(unittest.TestCase):
    def test_burger_best_case(self) -> None:
        order = make_order([RecipeId.BURGER])
        d = order.dishes[0]
        schedule = Schedule([entry(d, 0, CAROL, 0), entry(d, 1, ALICE, 15)])
        sim = Simulator(order, make_default_chefs(), schedule)
        self.assertEqual(sim.run(), 60)
        self.assertEqual(d.status, DishStatus.DONE)

    def test_step_by_step_status(self) -> None:
        order = make_order([RecipeId.BURGER])
        d = order.dishes[0]
        schedule = Schedule([entry(d, 0, CAROL, 0), entry(d, 1, ALICE, 15)])
        sim = Simulator(order, make_default_chefs(), schedule)
        tick = sim.step()
        self.assertEqual(tick.time, 0)
        self.assertEqual(d.status, DishStatus.IN_PROGRESS)
        tick = sim.step()
        self.assertEqual(tick.time, 15)
        self.assertEqual(len(tick.finished), 1)
        self.assertEqual(len(tick.started), 1)
        tick = sim.step()
        self.assertEqual(tick.time, 60)
        self.assertEqual(d.status, DishStatus.DONE)
        self.assertIsNone(sim.step())

    def test_missing_step_is_incomplete(self) -> None:
        order = make_order([RecipeId.BURGER])
        d = order.dishes[0]
        sim = Simulator(order, make_default_chefs(), Schedule([entry(d, 0, CAROL, 0)]))
        with self.assertRaises(SimulationError):
            sim.run()

    def test_chef_double_booked(self) -> None:
        order = make_order([RecipeId.BURGER, RecipeId.SALAD])
        b, s = order.dishes
        schedule = Schedule([
            entry(b, 0, CAROL, 0),
            entry(s, 0, CAROL, 10),  # Carol still busy until 15, and PREP occupied
        ])
        with self.assertRaises(SimulationError):
            Simulator(order, make_default_chefs(), schedule).run()

    def test_station_double_booked(self) -> None:
        order = make_order([RecipeId.BURGER, RecipeId.SALAD])
        b, s = order.dishes
        schedule = Schedule([entry(b, 0, CAROL, 0), entry(s, 0, BOB, 0)])
        with self.assertRaisesRegex(SimulationError, "station PREP"):
            Simulator(order, make_default_chefs(), schedule).run()

    def test_step_out_of_order(self) -> None:
        order = make_order([RecipeId.BURGER])
        d = order.dishes[0]
        schedule = Schedule([entry(d, 0, CAROL, 0), entry(d, 1, ALICE, 5)])
        with self.assertRaises(SimulationError):
            Simulator(order, make_default_chefs(), schedule).run()

    def test_wrong_duration(self) -> None:
        order = make_order([RecipeId.BURGER])
        d = order.dishes[0]
        bad = ScheduleEntry(d, 0, Station.PREP, CAROL, 0, 5)
        with self.assertRaisesRegex(SimulationError, "should take"):
            Simulator(order, make_default_chefs(), Schedule([bad]))

    def test_wrong_station(self) -> None:
        order = make_order([RecipeId.BURGER])
        d = order.dishes[0]
        bad = ScheduleEntry(d, 0, Station.GRILL, CAROL, 0, 15)
        with self.assertRaisesRegex(SimulationError, "must use"):
            Simulator(order, make_default_chefs(), Schedule([bad]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
