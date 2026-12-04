"""Event-driven kitchen scheduler.

schedule() runs a clock with a min-heap of step finish times:

    1. Ask find_next() for a (dish, chef) to start now; start it and push its
       finish time onto the heap. Repeat until find_next() returns None.
    2. Pop the earliest finish time, advance the clock, free that chef and
       station, move the dish to its next step (or mark it DONE and remove it
       from the remaining dishes).
    3. Go to 1 until every dish is DONE.

The only thing to change is find_next().
"""

import heapq

from chefs import Chef
from dish import Dish, DishStatus
from order import Order
from schedule import Schedule, ScheduleEntry
from station import Station


class Kitchen:
    def __init__(self, chefs: list[Chef]) -> None:
        self._chefs = chefs

    @property
    def chefs(self) -> list[Chef]:
        return self._chefs

    # ------------------------------------------------------------------
    # State helpers you can use inside find_next()
    # ------------------------------------------------------------------
    def next_step(self, dish: Dish) -> tuple[Station, int]:
        """(station, base_seconds) of the dish's next step."""
        return dish.recipe.ordered_steps[self._next_step[dish.id]]

    def next_step_index(self, dish: Dish) -> int:
        return self._next_step[dish.id]

    def is_ready(self, dish: Dish) -> bool:
        """Dish is not being worked on and its next station is free."""
        if dish.id in self._dish_busy or dish.status == DishStatus.DONE:
            return False
        station, _ = self.next_step(dish)
        return station not in self._station_busy

    def free_chefs(self) -> list[Chef]:
        return [c for c in self._chefs if c.id not in self._chef_busy]

    # ==================================================================
    # >>> EDITABLE REGION START: find_next() <<<
    # AGENTS: this function is the ONLY place you may edit in this file,
    # unless the user explicitly tells you otherwise.
    # ==================================================================
    def find_next(
        self, available_dishes: list[Dish], free_chefs: list[Chef]
    ) -> tuple[Dish, Chef] | None:
        """Pick a (dish, chef) to start now, or None to wait.

        The caller only passes dishes that are ready to start and chefs that
        are free; both lists are non-empty. Simple greedy: first with first.
        """
        return available_dishes[0], free_chefs[0]
    # ==================================================================
    # >>> EDITABLE REGION END: find_next() <<<
    # ==================================================================

    # ------------------------------------------------------------------
    # Event loop (no need to change)
    # ------------------------------------------------------------------
    def schedule(self, order: Order) -> Schedule:
        self._next_step: dict[int, int] = {}
        self._dish_busy: set[int] = set()
        self._chef_busy: set = set()
        self._station_busy: set[Station] = set()

        remaining: list[Dish] = []
        for dish in order.dishes:
            self._next_step[dish.id] = 0
            if dish.recipe.ordered_steps:
                dish.status = DishStatus.PENDING
                remaining.append(dish)
            else:
                dish.status = DishStatus.DONE

        entries: list[ScheduleEntry] = []
        heap: list[tuple[int, int, ScheduleEntry]] = []  # (end, seq, entry)
        seq = 0
        now = 0

        while remaining:
            # 1. Start as many steps as find_next() wants at this time.
            while True:
                available = [d for d in remaining if self.is_ready(d)]
                free = self.free_chefs()
                if not available or not free:
                    break
                choice = self.find_next(available, free)
                if choice is None:
                    break
                dish, chef = choice
                if not self.is_ready(dish):
                    raise ValueError(f"t={now}: dish {dish.id} is not ready")
                if chef.id in self._chef_busy:
                    raise ValueError(f"t={now}: chef {chef.name} is busy")

                station, base = self.next_step(dish)
                end = now + chef.time_for_step(station, base)
                entry = ScheduleEntry(dish, self._next_step[dish.id], station, chef, now, end)
                entries.append(entry)
                heapq.heappush(heap, (end, seq, entry))
                seq += 1

                self._dish_busy.add(dish.id)
                self._chef_busy.add(chef.id)
                self._station_busy.add(station)
                dish.status = DishStatus.IN_PROGRESS

            if not heap:
                break  # nothing running and find_next() started nothing: stuck

            # 2. Advance the clock and finish every step that ends now.
            now = heap[0][0]
            while heap and heap[0][0] == now:
                _, _, e = heapq.heappop(heap)
                self._dish_busy.discard(e.dish.id)
                self._chef_busy.discard(e.chef.id)
                self._station_busy.discard(e.station)
                self._next_step[e.dish.id] += 1
                if self._next_step[e.dish.id] == len(e.dish.recipe.ordered_steps):
                    e.dish.status = DishStatus.DONE
                    remaining.remove(e.dish)

        return Schedule(entries=entries)
