"""Tool handlers, called the way the LLM service calls them, with no model or network."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from agent.booking import TZ, AppointmentBook
from agent.listings import LeadBook
from agent.tools import SCHEMAS, TOOLS, register_tools

CALLER = "+971501234567"


class StubLLM:
    """Collects registered handlers and anything pushed upstream, like a Pipecat LLM service would."""

    def __init__(self):
        self.handlers: dict = {}
        self.pushed: list = []
        self.properties = None

    def register_function(self, name, handler):
        self.handlers[name] = handler

    async def push_frame(self, frame, direction):
        self.pushed.append(frame)


class Desk:
    """One call's worth of state, plus a helper to run a tool and get its result."""

    def __init__(self, phone: str = CALLER):
        self.llm, self.calendar, self.leads = StubLLM(), AppointmentBook(), LeadBook()
        register_tools(self.llm, self.calendar, caller_phone=phone, leads=self.leads)

    def run(self, tool: str, **arguments) -> dict:
        captured = {}

        async def result_callback(result, properties=None):
            captured["result"] = result
            self.llm.properties = properties

        params = SimpleNamespace(arguments=arguments, result_callback=result_callback, llm=self.llm)
        asyncio.run(self.llm.handlers[tool](params))
        return captured["result"]


@pytest.fixture
def desk() -> Desk:
    return Desk()


def next_monday() -> str:
    day = datetime.now(TZ).date() + timedelta(days=1)
    return (day + timedelta(days=(0 - day.weekday()) % 7)).isoformat()


def refs(result: dict, key: str = "listings") -> list[str]:
    return [card["ref"] for card in result[key]]


def test_every_schema_has_a_handler(desk):
    assert set(desk.llm.handlers) == {s.name for s in SCHEMAS} == {s.name for s in TOOLS.standard_tools}


@pytest.mark.parametrize("ref", ["PK-1042", "pk 1042", "pk1042"])
def test_listing_reference_is_found_however_it_is_written(desk, ref):
    result = desk.run("find_listing", ref=ref)
    assert result["found"] and result["listings"][0]["building"] == "Marina Gate 2"


def test_an_unknown_reference_is_reported_not_invented(desk):
    assert desk.run("find_listing", ref="PK-9999") == {"found": False, "reason": "No listing with that reference."}


def test_search_by_purpose_area_bedrooms_and_budget(desk):
    assert refs(desk.run("find_listing", purpose="sale", area="downtown", beds=2, max_price_aed=3_500_000)) == ["PK-2011"]
    assert desk.run("find_listing", purpose="sale", area="downtown", max_price_aed=1_000_000)["found"] is False


@pytest.mark.parametrize("area", ["JVC", "jvc", "Jumeirah Village"])
def test_local_area_names_are_understood(desk, area):
    assert refs(desk.run("find_listing", area=area, beds=0, purpose="rent")) == ["PK-1043"]


def test_short_area_names(desk):
    assert refs(desk.run("find_listing", area="Marina"))[0] == "PK-1042"
    assert refs(desk.run("find_listing", area="Downtown", beds=2))[0] == "PK-2011"


def test_listings_just_over_budget_are_offered(desk):
    within_ten_percent = desk.run("find_listing", area="JVC", beds=0, purpose="rent", max_price_aed=50_000)
    assert within_ten_percent["found"] is False
    assert refs(within_ten_percent, "slightly_over_budget") == ["PK-1043"]  # 52k on a 50k budget
    too_far = desk.run("find_listing", area="JVC", beds=0, purpose="rent", max_price_aed=40_000)
    assert "slightly_over_budget" not in too_far


def test_book_a_viewing_and_the_time_is_gone(desk):
    monday = next_monday()
    assert "10:00" in desk.run("check_availability", day=monday)["free_slots"]
    booked = desk.run(
        "book_viewing", name="Mohammed", service="Property viewing", day=monday, time="10:00", listing_ref="pk1042"
    )
    assert booked["booked"] and booked["listing_ref"] == "PK-1042"
    assert desk.calendar.appointments[0].phone == CALLER
    assert "10:00" not in desk.run("check_availability", day=monday)["free_slots"]


def test_a_viewing_of_a_listing_that_does_not_exist_is_refused(desk):
    result = desk.run(
        "book_viewing", name="Sara", service="Property viewing", day=next_monday(), time="10:00", listing_ref="PK-1"
    )
    assert result["booked"] is False and desk.calendar.appointments == []


def test_a_taken_time_comes_back_with_the_reason(desk):
    desk.run("book_viewing", name="Ali", service="Office meeting", day=next_monday(), time="10:00")
    again = desk.run("book_viewing", name="Sara", service="Office meeting", day=next_monday(), time="10:00")
    assert again == {"booked": False, "reason": "That slot is not available."}


def test_a_garbled_time_is_refused_politely(desk):
    result = desk.run("book_viewing", name="Ali", service="Office meeting", day=next_monday(), time="four")
    assert result["booked"] is False


def test_leads_keep_the_callers_number():
    desk = Desk(phone="+971559876543")
    assert desk.run("save_lead", name="Priya Nair", purpose="rent", area="JVC", beds=1, budget_aed=70000) == {
        "saved": True,
        "name": "Priya Nair",
    }
    lead = desk.leads.leads[0]
    assert (lead.phone, lead.budget_aed, lead.area) == ("+971559876543", 70000, "JVC")


def test_a_date_nobody_can_parse_returns_an_error(desk):
    assert "error" in desk.run("check_availability", day="next blue moon")


def test_end_call_hangs_up_and_stops_the_model_talking(desk):
    assert desk.run("end_call") == {"ok": True}
    assert type(desk.llm.pushed[0]).__name__ == "EndWorkerFrame"
    # anything written after hanging up would be read out to the caller
    assert desk.llm.properties is not None and desk.llm.properties.run_llm is False
