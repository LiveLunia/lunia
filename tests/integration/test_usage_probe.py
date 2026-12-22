import asyncio

import pytest

from lunia.llm.estimate import Estimator
from lunia.llm.models import StreamEnd, TextDelta, Usage
from lunia.xmlite import XMLiteParser
from scripts.probe_usage import measure


@pytest.mark.parametrize("group", ["A", "B", "C"])
def test_probe_never_parses_tail(group, monkeypatch):
    seen = []
    old = XMLiteParser.feed

    def track(self, text):
        seen.append(text)
        return old(self, text)

    monkeypatch.setattr(XMLiteParser, "feed", track)
    closed = []

    async def stream():
        try:
            yield TextDelta("<per")
            yield TextDelta("ceive>#1</perceive>tail")
            yield TextDelta("<poke/>")
            yield StreamEnd("test", "stop", Usage(1, 2, 3))
        finally:
            closed.append(True)

    result = asyncio.run(measure(group, stream(), "test"))
    assert closed and "".join(seen) == "<perceive>#1</perceive>"
    assert result["completed"] == (group != "B")
    assert result["remaining_received"] == ("tail" if group == "B" else "tail<poke/>")
    assert (result["usage"] is None) == (group == "B")


def test_calibration_is_model_specific():
    e = Estimator()
    for _ in range(7):
        e.observe(("p", "m"), 200, 300)
    assert e.adjust(("p", "m"), 200) == 200
    e.observe(("p", "m"), 200, 300)
    assert e.adjust(("p", "m"), 200) == 300
    assert e.adjust(("p", "other"), 200) == 200
