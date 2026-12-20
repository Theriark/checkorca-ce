"""The TicketSink seam (rnd-report-2 5.3): open a ticket in the MSP's PSA
when a job fails.

A TicketSink gets every FlipCreated after the evaluator's commit, like an
EventSubscriber (app/ext/events.py), through TicketSubscriber, which hands it
the flips to failing or missed only. It decides itself whether and where to
open, update or close a ticket. CE registers none (COMMUNITY_TICKET_SINKS is
empty) and opens no ticket; an edition adds sinks for its PSA connectors. A
sink that raises or times out is logged and skipped like any subscriber.
Frozen in phase C12 (EXTENSION_API_LEVEL 1).
"""

from collections.abc import Sequence
from typing import Final, Protocol

from app.ext.events import Event, FlipCreated, deliver

# The flips a ticket is about: a job that failed or did not report.
TICKET_STATES: Final = frozenset({"failing", "missed"})


class TicketSink(Protocol):
    """Opens tickets for flips; name is for logs."""

    name: str

    async def flip(self, event: FlipCreated) -> None:
        """A job turned failing or missed (the flip row is committed)."""
        ...


class TicketSubscriber:
    """The EventSubscriber that hands the sinks their flips, in order."""

    name = "tickets"

    def __init__(self, sinks: Sequence[TicketSink]) -> None:
        self.sinks = tuple(sinks)

    async def handle(self, event: Event) -> None:
        if not isinstance(event, FlipCreated) or event.to_state not in TICKET_STATES:
            return
        # One failing sink must not keep the others from their ticket.
        await deliver([_SinkSubscriber(sink) for sink in self.sinks], [event])


class _SinkSubscriber:
    """A TicketSink seen as an EventSubscriber, so deliver() bounds and logs it."""

    def __init__(self, sink: TicketSink) -> None:
        self.sink = sink
        self.name = f"ticket sink {sink.name}"

    async def handle(self, event: Event) -> None:
        assert isinstance(event, FlipCreated)
        await self.sink.flip(event)


# CE: no ticket is opened.
COMMUNITY_TICKET_SINKS: Final[tuple[TicketSink, ...]] = ()
