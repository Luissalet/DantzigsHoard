"""Closed periods and shared capacity along the plan's own time axis."""
from datetime import date, datetime, timedelta

from .models import UNIT_SECONDS


def merge(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        elif end > start:
            merged.append((start, end))
    return merged


def opening_hours(problem, name):
    """The weekly shifts of a machine, person or tool: its own, else the ones for all. ``None`` means always open."""
    weekly = problem.calendar.weekly if problem.calendar else {}
    return weekly[name] if name in weekly else weekly.get("*")


def shift_bounds(day, shift):
    begin = datetime.combine(day, datetime.strptime(shift.start, "%H:%M").time())
    if shift.end == "24:00":
        return begin, datetime.combine(day, datetime.min.time()) + timedelta(days=1)
    finish = datetime.combine(day, datetime.strptime(shift.end, "%H:%M").time())
    return begin, finish + timedelta(days=1) if finish <= begin else finish


def weekly_closures(problem, name, horizon):
    """Everything outside the opening hours within ``[0, horizon)``, in whole time units."""
    shifts = opening_hours(problem, name)
    if shifts is None:
        return
    unit = UNIT_SECONDS[problem.unit.strip().casefold()]
    origin = datetime.fromisoformat(problem.calendar.start)
    holidays = {date.fromisoformat(day) for day in problem.calendar.holidays}
    last = (origin + timedelta(seconds=horizon * unit)).date()
    day, opened = origin.date() - timedelta(days=1), []
    while day <= last:
        if day not in holidays:
            for shift in shifts:
                if day.weekday() in shift.days:
                    begin, finish = (int((moment - origin).total_seconds()) for moment in shift_bounds(day, shift))
                    opened.append((begin, finish))
        day += timedelta(days=1)
    cursor = 0
    for begin, finish in merge(opened):
        first, after = max(0, -(-begin // unit)), min(horizon, finish // unit)
        if after <= first:
            continue
        if first > cursor:
            yield cursor, first
        cursor = max(cursor, after)
    if cursor < horizon:
        yield cursor, horizon


def capacity_reductions(problem, pool, horizon):
    """``(start, end, taken)`` segments that never overlap: how much of the pool is missing at each time."""
    periods = [(window.start, min(window.end, horizon), pool.capacity - min(window.capacity, pool.capacity))
               for window in pool.unavailability if window.start < horizon]
    periods += [(start, end, pool.capacity) for start, end in weekly_closures(problem, pool.id, horizon)]
    marks = sorted({mark for start, end, _ in periods for mark in (start, end)})
    segments = []
    for start, end in zip(marks, marks[1:]):
        taken = max((amount for left, right, amount in periods if left <= start and end <= right), default=0)
        if not taken:
            continue
        if segments and segments[-1][1] == start and segments[-1][2] == taken:
            segments[-1] = (segments[-1][0], end, taken)
        else:
            segments.append((start, end, taken))
    return segments


def change_time(problem, resource, before, after):
    """Time to change families on a resource. The most specific rule wins; without one, the general change."""
    best, duration = -1, 0 if before == after else problem.family_change
    for rule in problem.setups:
        if rule.resource not in (None, resource) or rule.before not in (None, before) or rule.after not in (None, after):
            continue
        if before == after and (rule.before is None or rule.after is None):
            continue                                # staying in a family needs a change only when a rule says so
        rank = 4 * (rule.before is not None) + 2 * (rule.after is not None) + (rule.resource is not None)
        if rank > best:
            best, duration = rank, rule.duration
    return duration
