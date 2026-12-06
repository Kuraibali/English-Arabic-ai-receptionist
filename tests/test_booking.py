"""Calendar rules: opening hours, free times, double bookings and date parsing."""

from datetime import date, datetime, time, timedelta

import pytest

from agent.booking import HOURS, TZ, AppointmentBook, BookingError, parse_day, parse_time

MONDAY, TUESDAY, WEDNESDAY, THURSDAY, SUNDAY = 0, 1, 2, 3, 6


def upcoming(weekday: int) -> date:
    """The next date (after today) that falls on `weekday`."""
    day = datetime.now(TZ).date() + timedelta(days=1)
    return day + timedelta(days=(weekday - day.weekday()) % 7)


@pytest.fixture
def calendar() -> AppointmentBook:
    return AppointmentBook()


def test_an_open_day_runs_from_ten_to_half_past_six(calendar):
    slots = calendar.slots_for(upcoming(MONDAY))
    assert (slots[0], slots[-1], len(slots)) == (time(10, 0), time(18, 30), 18)


def test_office_hours_grid_matches_the_settings():
    assert len(HOURS.start_times()) == 18
    assert time(13, 30) in HOURS.start_times()


def test_nothing_is_offered_on_sunday(calendar):
    assert calendar.slots_for(upcoming(SUNDAY)) == []


def test_times_already_past_today_are_not_offered(calendar):
    day = upcoming(MONDAY)
    one_pm = datetime.combine(day, time(13, 0), TZ)
    assert calendar.slots_for(day, now=one_pm)[0] == time(13, 30)


def test_a_booked_time_disappears(calendar):
    day = upcoming(TUESDAY)
    calendar.book("Ali", "+971501234567", "Property viewing", day, time(11, 0))
    assert time(11, 0) not in calendar.slots_for(day)


def test_the_same_time_cannot_be_booked_twice(calendar):
    day = upcoming(WEDNESDAY)
    calendar.book("Ali", "+971501234567", "Property viewing", day, time(11, 0))
    with pytest.raises(BookingError, match="not available"):
        calendar.book("Sara", "+971551234567", "Office meeting", day, time(11, 0))


@pytest.mark.parametrize("at", [time(11, 15), time(9, 30), time(19, 0)])
def test_times_off_the_grid_are_refused(calendar, at):
    with pytest.raises(BookingError):
        calendar.book("Ali", "x", "Office meeting", upcoming(THURSDAY), at)


def test_unknown_services_are_refused(calendar):
    with pytest.raises(BookingError, match="Unknown service"):
        calendar.book("Ali", "x", "Dental check-up", upcoming(TUESDAY), time(11, 0))


@pytest.mark.parametrize(
    "spoken, offset",
    [("today", 0), ("Tomorrow", 1), ("  day after   tomorrow ", 2)],
)
def test_relative_days(spoken, offset):
    assert parse_day(spoken) == datetime.now(TZ).date() + timedelta(days=offset)


def test_iso_dates():
    assert parse_day("2027-01-05") == date(2027, 1, 5)


@pytest.mark.parametrize("text, expected", [("15:30", time(15, 30)), ("9:30", time(9, 30)), (" 16:00 ", time(16, 0))])
def test_clock_times(text, expected):
    assert parse_time(text) == expected


@pytest.mark.parametrize("text", ["4pm", "16", "25:00", ""])
def test_bad_clock_times_raise(text):
    with pytest.raises(ValueError):
        parse_time(text)
