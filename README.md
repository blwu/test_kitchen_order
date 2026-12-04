# test_kitchen_order

Kitchen order scheduling practice. Three chefs (Alice, Bob, Carol) with different
speeds per station (PREP / CHOP / GRILL) cook an order of dishes (BURGER, SALAD,
PASTA). Each dish's steps run in recipe order; a chef and a station handle one
step at a time. Goal: minimize the makespan (time the last dish is done).

## Your task
Implement `Kitchen.find_next()` in `src2/kitchen.py`. `schedule()` already runs an
event loop with a heap of finish times and calls `find_next(now, remaining)` to
pick the next `(dish, chef)` to start.

## Run
```bash
python src2/test_schedule.py                 # validity, solve time, makespan targets, large cases
python src2/test_schedule.py TestValidity    # one group
python src2/main.py                          # benchmark table (data/benchmark_cases.txt)
python src2/main.py grill_heavy              # one case + Gantt chart
python src2/simulator.py BURGER,PASTA --step # step through execution tick by tick
```
