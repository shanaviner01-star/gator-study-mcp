"""End-to-end tests: a real MCP client talks to the server in-process."""
import json

import pytest

try:
    from mcp.client import Client
except ImportError:  # SDK 1.x has no high-level Client
    pytest.skip("needs MCP SDK 2.x for the in-process client", allow_module_level=True)

from gator_mcp.server import mcp

pytestmark = pytest.mark.anyio

EXPECTED_TOOLS = {"list_courses", "get_assignments", "whats_next", "explain_priority",
                  "plan_study_time", "what_if_hours", "grade_at_stake"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def data(result):
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def test_all_tools_listed_and_read_only():
    async with Client(mcp) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert EXPECTED_TOOLS <= set(tools)
    assert all(tools[n].annotations.read_only_hint for n in EXPECTED_TOOLS)


async def test_whats_next_is_ranked():
    async with Client(mcp) as c:
        top = data(await c.call_tool("whats_next", {"limit": 3}))["top"]
    assert len(top) == 3
    assert [t["score"] for t in top] == sorted((t["score"] for t in top), reverse=True)


async def test_explain_priority_points_add_up():
    async with Client(mcp) as c:
        r = data(await c.call_tool("explain_priority", {"assignment": "warby"}))
    pts = sum(p["points"] for p in r["breakdown"].values())
    assert abs(pts - r["score"]) <= 0.3
    assert "Warby Parker" in r["assignment"]


async def test_unknown_assignment_returns_helpful_error():
    async with Client(mcp) as c:
        r = data(await c.call_tool("explain_priority", {"assignment": "quantum basket weaving"}))
    assert "error" in r and r["open_assignments"]


async def test_more_hours_never_hurts():
    async with Client(mcp) as c:
        r = data(await c.call_tool("what_if_hours", {"weekday_hours": 6, "weekend_hours": 6}))
    assert r["proposed"]["unscheduled_hours"] <= r["current"]["unscheduled_hours"]


async def test_course_filter_and_resource():
    async with Client(mcp) as c:
        r = data(await c.call_tool("get_assignments", {"course": "ism4212"}))
        res = await c.read_resource("gator://today")
    assert r["count"] > 0 and all(a["course"] == "ISM 4212" for a in r["assignments"])
    assert "Top priorities" in res.contents[0].text
