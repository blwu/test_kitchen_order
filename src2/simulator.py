"""Discrete-event simulator that executes a Schedule step by step.

The simulator does not trust the scheduler. It replays every ScheduleEntry on a
clock and checks the kitchen rules as it goes:

  * a chef works on one step at a time
  * a station holds one step at a time
  * a dish's steps run in recipe order, each after the previous one finished
  * the entry's station matches the recipe step
  * end - start equals the chef's time for that step

When the clock runs out of events every dish must be DONE; the final clock
value is the real makespan.

Usage:
    python simulator.py                      # default order, full trace
    python simulator.py BURGER,PASTA,SALAD   # custom order
    python simulator.py BURGER,PASTA --step  # press Enter to advance each tick
"""

from dataclasses import dataclass, field
import sys
import time

from chefs import Chef, make_default_chefs
from dish import Dish, DishStatus
from kitchen import Kitchen
from order import Order
from recipes import RecipeId, make_recipe
from schedule import Schedule, ScheduleEntry
from station import Station


class SimulationError(Exception):
    """Raised when a schedule breaks a kitchen rule."""


@dataclass
class TickResult:
    time: int
    finished: list[ScheduleEntry]
    started: list[ScheduleEntry]


@dataclass
class SimulationResult:
    makespan: int
    solve_seconds: float
    completed: bool
    ticks: int
    chef_busy: dict[str, int] = field(default_factory=dict)

    def utilization(self, chef_name: str) -> float:
        if self.makespan == 0:
            return 0.0
        return self.chef_busy.get(chef_name, 0) / self.makespan


def make_order(recipe_ids: tuple[RecipeId, ...] | list[RecipeId], order_id: int = 1) -> Order:
    dishes = [Dish(i + 1, make_recipe(rid)) for i, rid in enumerate(recipe_ids)]
    return Order(order_id, dishes)


class Simulator:
    def __init__(self, order: Order, chefs: list[Chef], schedule: Schedule) -> None:
        self.order = order
        self.chefs = chefs
        self.schedule = schedule
        self.clock = 0
        self.ticks = 0

        self._chef_by_id = {chef.id: chef for chef in chefs}
        self._dish_ids = {id(dish) for dish in order.dishes}
        self._starts = sorted(schedule.entries, key=lambda e: (e.start, e.end))
        self._start_idx = 0
        self._running: list[ScheduleEntry] = []

        self._chef_busy: dict[int, ScheduleEntry] = {}
        self._station_busy: dict[Station, ScheduleEntry] = {}
        self._dish_next_step: dict[int, int] = {id(d): 0 for d in order.dishes}
        self._dish_running: set[int] = set()
        self.chef_work_time: dict[str, int] = {chef.name: 0 for chef in chefs}

        for dish in order.dishes:
            dish.status = DishStatus.PENDING
        self._validate_static()

    # ------------------------------------------------------------------
    # Static checks (things that do not depend on the clock)
    # ------------------------------------------------------------------
    def _validate_static(self) -> None:
        seen: set[tuple[int, int]] = set()
        for e in self.schedule.entries:
            if id(e.dish) not in self._dish_ids:
                raise SimulationError(f"Entry references a dish not in the order: {e.dish}")
            if e.chef.id not in self._chef_by_id:
                raise SimulationError(f"Entry references unknown chef: {e.chef.name}")
            steps = e.dish.recipe.ordered_steps
            if not 0 <= e.step_index < len(steps):
                raise SimulationError(
                    f"Dish {e.dish.id} ({e.dish.recipe.name}) has no step {e.step_index}"
                )
            key = (id(e.dish), e.step_index)
            if key in seen:
                raise SimulationError(
                    f"Dish {e.dish.id} step {e.step_index} is scheduled more than once"
                )
            seen.add(key)

            station, base = steps[e.step_index]
            if e.station != station:
                raise SimulationError(
                    f"Dish {e.dish.id} step {e.step_index} must use {station.value}, "
                    f"schedule says {e.station.value}"
                )
            if e.start < 0:
                raise SimulationError(f"Negative start time: {e}")
            expected = e.chef.time_for_step(station, base)
            if e.end - e.start != expected:
                raise SimulationError(
                    f"Dish {e.dish.id} step {e.step_index} by {e.chef.name} should take "
                    f"{expected}s, schedule says {e.end - e.start}s"
                )

    # ------------------------------------------------------------------
    # Clock
    # ------------------------------------------------------------------
    def done(self) -> bool:
        return self._start_idx >= len(self._starts) and not self._running

    def _next_event_time(self) -> int | None:
        candidates = [e.end for e in self._running]
        if self._start_idx < len(self._starts):
            candidates.append(self._starts[self._start_idx].start)
        return min(candidates) if candidates else None

    def step(self) -> TickResult | None:
        """Advance the clock to the next event time and process it.

        Finishing steps are processed before starting steps at the same time,
        so a chef/station freed at t can be reused at t.
        """
        t = self._next_event_time()
        if t is None:
            return None
        self.clock = t

        finished = [e for e in self._running if e.end == t]
        for e in finished:
            self._finish(e)
        self._running = [e for e in self._running if e.end != t]

        started = []
        while self._start_idx < len(self._starts) and self._starts[self._start_idx].start == t:
            e = self._starts[self._start_idx]
            self._start(e)
            self._running.append(e)
            started.append(e)
            self._start_idx += 1

        return TickResult(t, finished, started)

    def _start(self, e: ScheduleEntry) -> None:
        dk = id(e.dish)
        if e.chef.id in self._chef_busy:
            other = self._chef_busy[e.chef.id]
            raise SimulationError(
                f"t={self.clock}: {e.chef.name} is still busy with dish {other.dish.id} "
                f"step {other.step_index} (until {other.end})"
            )
        if e.station in self._station_busy:
            other = self._station_busy[e.station]
            raise SimulationError(
                f"t={self.clock}: station {e.station.value} is occupied by dish "
                f"{other.dish.id} step {other.step_index} (until {other.end})"
            )
        if dk in self._dish_running:
            raise SimulationError(
                f"t={self.clock}: dish {e.dish.id} is already being worked on"
            )
        if self._dish_next_step[dk] != e.step_index:
            raise SimulationError(
                f"t={self.clock}: dish {e.dish.id} step {e.step_index} started before "
                f"step {self._dish_next_step[dk]} finished"
            )
        self._chef_busy[e.chef.id] = e
        self._station_busy[e.station] = e
        self._dish_running.add(dk)
        e.dish.status = DishStatus.IN_PROGRESS

    def _finish(self, e: ScheduleEntry) -> None:
        dk = id(e.dish)
        del self._chef_busy[e.chef.id]
        del self._station_busy[e.station]
        self._dish_running.discard(dk)
        self._dish_next_step[dk] += 1
        self.chef_work_time[e.chef.name] += e.end - e.start
        if self._dish_next_step[dk] == len(e.dish.recipe.ordered_steps):
            e.dish.status = DishStatus.DONE

    def run(self) -> int:
        """Run to the end, return makespan. Raises if order is not complete."""
        ticks = 0
        while self.step() is not None:
            ticks += 1
        self.ticks = ticks
        if not self.order.is_complete():
            missing = [
                f"dish {d.id} ({d.recipe.name}) at step {self._dish_next_step[id(d)]}"
                for d in self.order.dishes
                if d.status != DishStatus.DONE
            ]
            raise SimulationError("Order not complete: " + ", ".join(missing))
        return self.clock

    # ------------------------------------------------------------------
    # Pretty printing
    # ------------------------------------------------------------------
    def describe_tick(self, tick: TickResult) -> str:
        lines = [f"t={tick.time:>5}s"]
        for e in tick.finished:
            lines.append(f"    DONE   {_fmt(e)}")
        for e in tick.started:
            lines.append(f"    START  {_fmt(e)}")
        statuses = " ".join(
            f"#{d.id}:{d.status.value[0]}" for d in self.order.dishes
        )
        lines.append(f"    dishes {statuses}   (P=pending I=in-progress D=done)")
        return "\n".join(lines)


def _fmt(e: ScheduleEntry) -> str:
    return (
        f"dish #{e.dish.id:<2} {e.dish.recipe.name:<6} step {e.step_index} "
        f"{e.station.value:<5} {e.chef.name:<5} [{e.start:>4} -> {e.end:>4}]"
    )


def gantt(schedule: Schedule, chefs: list[Chef], scale: int = 15) -> str:
    """ASCII Gantt chart: one row per chef, one char per `scale` seconds."""
    width = (schedule.makespan + scale - 1) // scale
    rows = []
    for chef in chefs:
        row = ["."] * width
        for e in schedule.entries:
            if e.chef.id != chef.id:
                continue
            mark = e.station.value[0]
            for i in range(e.start // scale, (e.end + scale - 1) // scale):
                row[i] = mark
        rows.append(f"{chef.name:<6}|{''.join(row)}|")
    rows.append(f"{'':6} 1 char = {scale}s, P=PREP C=CHOP G=GRILL")
    return "\n".join(rows)


def simulate(
    recipe_ids: tuple[RecipeId, ...] | list[RecipeId],
    kitchen: Kitchen | None = None,
) -> tuple[SimulationResult, Simulator]:
    """Solve + execute an order. Returns the verified result."""
    chefs = kitchen.chefs if kitchen else make_default_chefs()
    kitchen = kitchen or Kitchen(chefs)
    order = make_order(recipe_ids)

    t0 = time.perf_counter()
    schedule = kitchen.schedule(order)
    solve_seconds = time.perf_counter() - t0

    sim = Simulator(order, chefs, schedule)
    makespan = sim.run()
    result = SimulationResult(
        makespan=makespan,
        solve_seconds=solve_seconds,
        completed=order.is_complete(),
        ticks=sim.ticks,
        chef_busy=dict(sim.chef_work_time),
    )
    return result, sim


def main(argv: list[str]) -> None:
    interactive = "--step" in argv
    args = [a for a in argv if not a.startswith("--")]
    names = args[0].split(",") if args else ["BURGER", "SALAD", "PASTA", "BURGER", "PASTA"]
    recipe_ids = [RecipeId[n.strip().upper()] for n in names]

    chefs = make_default_chefs()
    kitchen = Kitchen(chefs)
    order = make_order(recipe_ids)

    t0 = time.perf_counter()
    schedule = kitchen.schedule(order)
    solve_seconds = time.perf_counter() - t0
    print(f"Order: {', '.join(r.name for r in recipe_ids)}")
    print(f"Solved in {solve_seconds * 1000:.1f} ms, planned makespan {schedule.makespan}s\n")

    sim = Simulator(order, chefs, schedule)
    while True:
        tick = sim.step()
        if tick is None:
            break
        print(sim.describe_tick(tick))
        if interactive:
            input("    [Enter] next tick ")

    if not order.is_complete():
        raise SimulationError("Order not complete at end of simulation")

    print(f"\nAll {len(order.dishes)} dishes DONE at t={sim.clock}s\n")
    print(gantt(schedule, chefs))
    print()
    for chef in chefs:
        busy = sim.chef_work_time[chef.name]
        pct = 100 * busy / sim.clock if sim.clock else 0
        print(f"  {chef.name:<6} busy {busy:>5}s ({pct:5.1f}%)")


if __name__ == "__main__":
    main(sys.argv[1:])
