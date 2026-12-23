"""扣费周期计算。js/calc.js 有一份相同逻辑，两边共用 tests/cycles.json 用例。"""
from calendar import monthrange
from datetime import date, timedelta

UNITS = ('day', 'week', 'month', 'year')
DAYS = {'day': 1, 'week': 7, 'month': 30.4, 'year': 365}


def add_months(day, count):
    index = day.year * 12 + day.month - 1 + count
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def occurrence(anchor, unit, every, k):
    """第 k 次扣费日。总是从锚点推算，1 月 31 日的下一次是 2 月 28 日，再下一次仍是 3 月 31 日。"""
    if unit in ('day', 'week'):
        return anchor + timedelta(days=k * every * (7 if unit == 'week' else 1))
    return add_months(anchor, k * every * (12 if unit == 'year' else 1))


def length(unit, every):
    return DAYS[unit] * every


def next_on(anchor, unit, every, day):
    """锚点当天或之后、且不早于 day 的第一次扣费日。"""
    k = max(0, int((day - anchor).days / length(unit, every)) - 1)
    while occurrence(anchor, unit, every, k) < day:
        k += 1
    return occurrence(anchor, unit, every, k)


def nearest(anchor, unit, every, day):
    """离 day 最近的扣费日，可以早于锚点。"""
    k = int((day - anchor).days / length(unit, every))
    return min((occurrence(anchor, unit, every, i) for i in range(k - 2, k + 3)), key=lambda d: abs((d - day).days))


def between(anchor, unit, every, start, end):
    day = next_on(anchor, unit, every, max(start, anchor))
    while day <= end:
        yield day
        day = next_on(anchor, unit, every, day + timedelta(days=1))


def cycle_of(days):
    """天数 → 周期，识别不出返回 None。"""
    for low, high, cycle in ((6, 8, ('week', 1)), (26, 35, ('month', 1)), (57, 64, ('month', 2)), (86, 95, ('month', 3)),
                             (178, 187, ('month', 6)), (355, 375, ('year', 1)), (720, 740, ('year', 2))):
        if low <= days <= high:
            return cycle
    return None


def detect(dates, minimum=3):
    """从一串扣费日期里找规律，至少 minimum 次且八成以上间隔一致。"""
    dates = sorted(set(dates))
    if len(dates) < minimum:
        return None
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    cycle = cycle_of(sorted(gaps)[len(gaps) // 2])
    if not cycle:
        return None
    return cycle if sum(cycle_of(g) == cycle for g in gaps) >= 0.8 * len(gaps) else None
