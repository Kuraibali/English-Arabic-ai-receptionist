"""The office calendar: opening hours, free times and booked visits.

Everything lives in memory so the demo needs no database. To use a real
calendar or CRM, replace AppointmentBook with a class that has the same
three members: `appointments`, `slots_for()` and `book()`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Dubai")

# Bookable visit types. The receptionist must use one of these names exactly.
SERVICES = ["Property viewing", "Valuation visit", "Office meeting"]

SUNDAY = 6


@dataclass(frozen=True)
class OfficeHours:
    opens: time = time(10, 0)
    closes: time = time(19, 0)
    step: timedelta = timedelta(minutes=30)
    days_off: frozenset[int] = frozenset({SUNDAY})

    def is_open_on(self, day: date) -> bool:
        return day.weekday() not in self.days_off

    def start_times(self) -> list[time]:
        """Every slot start between opening and closing, e.g. 10:00, 10:30 ... 18:30."""
        first = datetime.combine(date.min, self.opens)
        last = datetime.combine(date.min, self.closes)
        count = int((last - first) / self.step)
        return [(first + i * self.step).time() for i in range(count)]


HOURS = OfficeHours()


class BookingError(ValueError):
    """Raised with a sentence the receptionist can pass on to the caller."""


@dataclass
class Appointment:
    name: str
    phone: str
    service: str
    start: datetime
    listing_ref: str | None = None


@dataclass
class AppointmentBook:
    hours: OfficeHours = HOURS
    appointments: list[Appointment] = field(default_factory=list)

    def _taken_on(self, day: date) -> set[time]:
        return {a.start.time() for a in self.appointments if a.start.date() == day}

    def slots_for(self, day: date, now: datetime | None = None) -> list[time]:
        """Free start times on `day`, leaving out booked ones and any already past."""
        if not self.hours.is_open_on(day):
            return []
        now = now or datetime.now(TZ)
        taken = self._taken_on(day)
        return [
            t for t in self.hours.start_times()
            if t not in taken and datetime.combine(day, t, TZ) > now
        ]

    def book(
        self,
        name: str,
        phone: str,
        service: str,
        day: date,
        at: time,
        listing_ref: str | None = None,
    ) -> Appointment:
        if service not in SERVICES:
            raise BookingError(f"Unknown service. One of: {', '.join(SERVICES)}.")
        if at not in self.slots_for(day):
            raise BookingError("That slot is not available.")
        visit = Appointment(name, phone, service, datetime.combine(day, at, TZ), listing_ref)
        self.appointments.append(visit)
        return visit


RELATIVE_DAYS = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}


def parse_day(text: str) -> date:
    """'today', 'tomorrow', 'day after tomorrow' or an ISO date (YYYY-MM-DD)."""
    word = " ".join(text.lower().split())
    if word in RELATIVE_DAYS:
        return datetime.now(TZ).date() + timedelta(days=RELATIVE_DAYS[word])
    return date.fromisoformat(word)


def parse_time(text: str) -> time:
    """A 24-hour clock time such as '16:00' or '9:30'."""
    try:
        hours, minutes = text.strip().split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as e:
        raise ValueError(f"Not a 24-hour time: {text!r}") from e
