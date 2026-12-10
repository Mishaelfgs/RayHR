"""Pure, database-free tests of the deterministic leave rules."""

from datetime import date
from decimal import Decimal

from app.services.leave import prorated_entitlement, round_half, working_dates, working_days


def test_working_days_exclude_weekends_and_holidays():
    # Mon 7 Dec 2026 .. Sun 13 Dec 2026 -> 5 weekdays
    assert working_days(date(2026, 12, 7), date(2026, 12, 13), set()) == 5
    # Christmas (Fri 25) and Boxing Day observed (Mon 28) excluded
    hols = {date(2026, 12, 25), date(2026, 12, 28)}
    assert working_days(date(2026, 12, 21), date(2026, 12, 31), hols) == 7
    assert date(2026, 12, 25) not in working_dates(date(2026, 12, 21), date(2026, 12, 31), hols)


def test_half_day_and_non_working_ranges():
    assert working_days(date(2026, 12, 8), date(2026, 12, 8), set(), half_day=True) == Decimal(
        "0.5")
    assert working_days(date(2026, 12, 12), date(2026, 12, 13), set()) == 0  # weekend
    assert working_days(date(2026, 12, 12), date(2026, 12, 12), set(), half_day=True) == 0


def test_rounding_to_half_days():
    assert round_half(Decimal("12.24")) == Decimal("12")
    assert round_half(Decimal("12.25")) == Decimal("12.5")
    assert round_half(Decimal("12.76")) == Decimal("13")


def test_prorated_entitlement():
    full = prorated_entitlement(Decimal(25), 2026, date(2020, 1, 1), None)
    assert full == 25
    # Joined 1 July 2026: 184 of 365 days -> 12.6 -> 12.5
    assert prorated_entitlement(Decimal(25), 2026, date(2026, 7, 1), None) == Decimal("12.5")
    # Left 31 March 2026: 90/365 * 25 = 6.16 -> 6
    assert prorated_entitlement(Decimal(25), 2026, date(2019, 5, 1), date(2026, 3, 31)) == 6
    # Not employed in the year
    assert prorated_entitlement(Decimal(25), 2026, date(2027, 1, 4), None) == 0
    assert prorated_entitlement(Decimal(25), 2026, date(2019, 1, 1), date(2025, 6, 30)) == 0
    # Leap year
    assert prorated_entitlement(Decimal(366), 2028, date(2028, 1, 1), None) == 366
