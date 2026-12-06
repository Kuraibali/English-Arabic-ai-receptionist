"""What the receptionist can do during a call, and the code behind each action.

Each tool has a schema (what the model sees) and a handler (what runs). The model
never states a listing, price or free time unless one of these returned it.
"""

from __future__ import annotations

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import EndWorkerFrame, FunctionCallResultProperties
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.llm_service import FunctionCallParams

from .booking import SERVICES, AppointmentBook, BookingError, parse_day, parse_time
from .listings import Lead, LeadBook, close_matches, find_listings, get_listing, listing_card

DAY_FORMAT = "YYYY-MM-DD, 'today' or 'tomorrow'"
NAME_FORMAT = "Caller's name in English letters, spelled the way they would (e.g. Mohammed Al Hashimi, Priya Nair)"


def _schema(tool: str, description: str, required: list[str] | None = None, properties: dict | None = None) -> FunctionSchema:
    return FunctionSchema(name=tool, description=description, properties=properties or {}, required=required or [])


SCHEMAS = [
    _schema(
        "find_listing",
        "Look up one listing by reference, or search by purpose, area, bedrooms and budget. "
        "Call this before describing any property.",
        properties={
            "ref": {"type": "string", "description": "Listing reference the caller gave, e.g. PK-1042"},
            "purpose": {"type": "string", "enum": ["rent", "sale"]},
            "area": {"type": "string", "description": "Area in English: Dubai Marina, JVC, Downtown Dubai..."},
            "beds": {"type": "integer", "description": "Number of bedrooms, 0 for a studio"},
            "max_price_aed": {"type": "integer", "description": "Top budget in AED; yearly rent for rentals"},
        },
    ),
    _schema(
        "check_availability",
        "Get the free visit times for one day.",
        required=["day"],
        properties={"day": {"type": "string", "description": DAY_FORMAT}},
    ),
    _schema(
        "book_viewing",
        "Book a visit. Only call this after reading the details back and hearing the caller agree.",
        required=["name", "service", "day", "time"],
        properties={
            "name": {"type": "string", "description": NAME_FORMAT},
            "service": {"type": "string", "enum": SERVICES, "description": "One of the listed services, word for word"},
            "day": {"type": "string", "description": DAY_FORMAT},
            "time": {"type": "string", "description": "A free slot from check_availability, 24-hour HH:MM"},
            "listing_ref": {"type": "string", "description": "Which listing, for a property viewing"},
        },
    ),
    _schema(
        "save_lead",
        "Record what the caller wants so an agent can follow up. Use it as soon as you know their name "
        "and whether they want to rent, buy or sell.",
        required=["name", "purpose"],
        properties={
            "name": {"type": "string", "description": NAME_FORMAT},
            "purpose": {"type": "string", "enum": ["rent", "buy", "sell", "other"]},
            "area": {"type": "string"},
            "beds": {"type": "integer"},
            "budget_aed": {"type": "integer"},
            "move_date": {"type": "string", "description": "When they want to move or buy: their words, or YYYY-MM"},
            "notes": {"type": "string", "description": "Other useful details, in English"},
        },
    ),
    _schema(
        "end_call",
        "Hang up. Use it only after saying goodbye, once the caller has nothing more to ask.",
    ),
]

TOOLS = ToolsSchema(standard_tools=SCHEMAS)

NO_SUCH_LISTING = "No listing with that reference."


class ReceptionTools:
    """Handlers for one call. `caller_phone` is attached to every booking and lead."""

    def __init__(self, calendar: AppointmentBook, leads: LeadBook, caller_phone: str):
        self.calendar = calendar
        self.leads = leads
        self.caller_phone = caller_phone

    async def find_listing(self, params: FunctionCallParams):
        args = params.arguments
        if args.get("ref"):
            listing = get_listing(args["ref"])
            reply = (
                {"found": True, "listings": [listing_card(listing)]}
                if listing
                else {"found": False, "reason": NO_SUCH_LISTING}
            )
            return await params.result_callback(reply)

        wanted = {k: args.get(k) for k in ("purpose", "area", "beds", "max_price_aed")}
        hits = find_listings(**wanted)
        reply = {"found": bool(hits), "listings": [listing_card(l) for l in hits]}
        if not hits:
            stretch = close_matches(**wanted)
            if stretch:
                reply["slightly_over_budget"] = [listing_card(l) for l in stretch]
                reply["note"] = "Nothing within budget. These fit everything else and cost a little more; you may mention them."
        await params.result_callback(reply)

    async def check_availability(self, params: FunctionCallParams):
        try:
            day = parse_day(params.arguments["day"])
        except ValueError:
            return await params.result_callback({"error": "Could not understand the date."})
        free = [slot.strftime("%H:%M") for slot in self.calendar.slots_for(day)]
        await params.result_callback({"day": day.isoformat(), "free_slots": free})

    async def book_viewing(self, params: FunctionCallParams):
        args = params.arguments
        listing = None
        if args.get("listing_ref"):
            listing = get_listing(args["listing_ref"])
            if listing is None:
                return await params.result_callback({"booked": False, "reason": NO_SUCH_LISTING})
        try:
            visit = self.calendar.book(
                name=args["name"],
                phone=self.caller_phone,
                service=args["service"],
                day=parse_day(args["day"]),
                at=parse_time(args["time"]),
                listing_ref=listing.ref if listing else None,
            )
        except (BookingError, ValueError) as problem:
            return await params.result_callback({"booked": False, "reason": str(problem)})
        await params.result_callback({
            "booked": True,
            "name": visit.name,
            "service": visit.service,
            "when": f"{visit.start:%A %d %B, %H:%M}",
            "listing_ref": visit.listing_ref,
        })

    async def save_lead(self, params: FunctionCallParams):
        args = params.arguments
        optional = ("area", "beds", "budget_aed", "move_date", "notes")
        lead = Lead(
            name=args["name"],
            phone=self.caller_phone,
            purpose=args["purpose"],
            **{k: args.get(k) for k in optional},
        )
        self.leads.save(lead)
        await params.result_callback({"saved": True, "name": lead.name})

    async def end_call(self, params: FunctionCallParams):
        # The goodbye is already spoken. run_llm=False stops another model reply,
        # which the voice would otherwise read out after the line is closed.
        await params.result_callback({"ok": True}, properties=FunctionCallResultProperties(run_llm=False))
        await params.llm.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)


def register_tools(llm, book: AppointmentBook, caller_phone: str, leads: LeadBook | None = None) -> ReceptionTools:
    """Attach every tool handler to the LLM service (or to anything with register_function)."""
    tools = ReceptionTools(book, leads if leads is not None else LeadBook(), caller_phone)
    for schema in SCHEMAS:
        llm.register_function(schema.name, getattr(tools, schema.name))
    return tools
