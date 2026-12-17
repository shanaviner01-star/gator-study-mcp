"""Gator Study MCP server.

Gives AI assistants (Claude, ChatGPT, Cursor, any MCP client) safe, read-only tools
to answer questions about a UF student's Canvas workload:

    "What should I work on first?"        -> whats_next
    "Why is Exam 2 ranked so high?"       -> explain_priority
    "Plan my week, I can do 3h a night"   -> plan_study_time
    "What if I study 2 more hours/day?"   -> what_if_hours
    "How much of my DB grade is due soon?"-> grade_at_stake

Scoring and scheduling come from the gator-deadline-copilot engine, so the AI explains
deterministic, tested results instead of guessing. Runs on a demo semester by default;
set CANVAS_TOKEN to use real UF Canvas data.
"""
from __future__ import annotations

import os
import time
from collections import defaultdict
from datetime import datetime, timedelta
from difflib import get_close_matches

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer
except ImportError:  # SDK 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer
from mcp.types import ToolAnnotations

from copilot.demo import demo_assignments
from copilot.models import Assignment
from copilot.planner import build_plan
from copilot.priority import WEIGHTS, score_assignments

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
CACHE_SECONDS = 300

mcp = MCPServer(
    name="gator-study",
    instructions=(
        "Tools for a University of Florida student's Canvas workload. Use whats_next for "
        "'what should I do first', explain_priority to justify a ranking, plan_study_time for "
        "schedules, and what_if_hours to compare study-hour options. All tools are read-only. "
        "Scores are 0-100 and combine urgency (50%), grade impact (35%) and workload pressure (15%). "
        "Always mention when results come from demo data."
    ),
)

_cache: dict = {"at": 0.0, "items": None, "source": None}


def _load() -> tuple[list[Assignment], str]:
    """Fetch assignments (cached for 5 minutes). Demo data unless CANVAS_TOKEN is set."""
    if _cache["items"] is not None and time.time() - _cache["at"] < CACHE_SECONDS:
        return _cache["items"], _cache["source"]
    now = datetime.now().astimezone()
    if os.environ.get("CANVAS_TOKEN"):
        from copilot.canvas import CanvasClient
        items, source = CanvasClient().upcoming_assignments(), "canvas"
    else:
        items, source = demo_assignments(now), "demo"
    _cache.update(at=time.time(), items=items, source=source)
    return items, source


def _ranked() -> tuple[list[Assignment], str, datetime]:
    now = datetime.now().astimezone()
    items, source = _load()
    # score a copy so cached raw data stays clean between calls
    fresh = [Assignment(**{k: getattr(a, k) for k in (
        "id", "course_code", "course_name", "name", "due_at", "points_possible", "group_name",
        "group_weight", "group_points_total", "submission_types", "submitted", "html_url")}) for a in items]
    return score_assignments(fresh, now), source, now


def _brief(a: Assignment) -> dict:
    return {
        "name": a.name,
        "course": a.course_code,
        "due": a.due_at.strftime("%a %b %d, %I:%M %p"),
        "score": round(a.priority),
        "tier": a.tier,
        "risk": a.risk,
        "worth_pct_of_grade": a.grade_share,
        "est_hours": a.est_hours,
        "why": "; ".join(a.reasons),
    }


def _find(ranked: list[Assignment], query: str) -> Assignment | None:
    q = query.lower().strip()
    for a in ranked:
        if q == a.id.lower() or q in a.name.lower():
            return a
    # every word of the query appears in the name ("exam 2 database" -> "Exam 2: ... (ISM 4212)")
    words = q.split()
    for a in ranked:
        if words and all(w in f"{a.name} {a.course_name}".lower() for w in words):
            return a
    # last resort: typo-tolerant match on the whole name, kept strict to avoid wrong answers
    match = get_close_matches(q, [a.name.lower() for a in ranked], n=1, cutoff=0.75)
    return next((a for a in ranked if match and a.name.lower() == match[0]), None)


def _match_course(code: str, wanted: str | None) -> bool:
    if not wanted:
        return True
    norm = lambda s: s.replace(" ", "").lower()
    return norm(wanted) in norm(code)


# ----------------------------------------------------------------------------- tools

@mcp.tool(annotations=READ_ONLY)
def list_courses() -> dict:
    """List the student's active courses with open-assignment counts and the next deadline."""
    ranked, source, _ = _ranked()
    courses: dict[str, dict] = {}
    for a in sorted(ranked, key=lambda x: x.due_at):
        c = courses.setdefault(a.course_code, {"course": a.course_code, "name": a.course_name,
                                                "open_assignments": 0, "next_due": None})
        c["open_assignments"] += 1
        c["next_due"] = c["next_due"] or f"{a.name} ({a.due_at:%a %b %d})"
    return {"source": source, "courses": list(courses.values())}


@mcp.tool(annotations=READ_ONLY)
def get_assignments(course: str | None = None, days_ahead: int = 14) -> dict:
    """Upcoming open assignments, soonest first.

    Args:
        course: optional course code filter, e.g. "ISM 4212" or "ism4212"
        days_ahead: only include work due within this many days (default 14)
    """
    ranked, source, now = _ranked()
    cutoff = now + timedelta(days=days_ahead)
    rows = [a for a in ranked if _match_course(a.course_code, course) and a.due_at <= cutoff]
    return {"source": source, "count": len(rows),
            "assignments": [_brief(a) for a in sorted(rows, key=lambda x: x.due_at)]}


@mcp.tool(annotations=READ_ONLY)
def whats_next(limit: int = 3) -> dict:
    """The top assignments to work on right now, ranked by priority score with reasons."""
    ranked, source, _ = _ranked()
    return {"source": source, "top": [_brief(a) for a in ranked[:max(1, min(limit, 10))]]}


@mcp.tool(annotations=READ_ONLY)
def explain_priority(assignment: str) -> dict:
    """Explain exactly how an assignment's priority score was calculated.

    Args:
        assignment: assignment name or part of it, e.g. "exam 2" or "warby parker"
    """
    ranked, source, _ = _ranked()
    a = _find(ranked, assignment)
    if not a:
        return {"error": f"No open assignment matches '{assignment}'.",
                "open_assignments": [x.name for x in ranked]}
    parts = {
        "urgency": {"value": a.urgency, "weight": WEIGHTS["urgency"],
                    "points": round(100 * WEIGHTS["urgency"] * a.urgency, 1),
                    "meaning": f"{a.hours_left:g} hours left; urgency halves every 72 hours"},
        "grade_impact": {"value": a.impact, "weight": WEIGHTS["impact"],
                         "points": round(100 * WEIGHTS["impact"] * a.impact, 1),
                         "meaning": f"worth {a.grade_share}% of the {a.course_code} grade (15%+ = max)"},
        "workload_pressure": {"value": a.pressure, "weight": WEIGHTS["pressure"],
                              "points": round(100 * WEIGHTS["pressure"] * a.pressure, 1),
                              "meaning": f"~{a.est_hours:g}h of work vs. about 4 focused hours per day left"},
    }
    rank = ranked.index(a) + 1
    return {"source": source, "assignment": a.name, "course": a.course_code,
            "score": a.priority, "rank": f"{rank} of {len(ranked)}", "tier": a.tier,
            "risk": a.risk, "breakdown": parts}


@mcp.tool(annotations=READ_ONLY)
def plan_study_time(days: int = 7, weekday_hours: float = 4, weekend_hours: float = 5) -> dict:
    """Build a day-by-day study plan (earliest deadline first, load-balanced).

    Args:
        days: how many days of the plan to return (1-14)
        weekday_hours: focused study hours available Monday-Friday
        weekend_hours: focused study hours available Saturday-Sunday
    """
    ranked, source, now = _ranked()
    plan = build_plan(ranked, now, 14, weekday_hours, weekend_hours)
    days = max(1, min(days, 14))
    by_day: dict[str, list] = defaultdict(list)
    for b in plan["blocks"]:
        by_day[b["date"]].append(f"{b['hours']:g}h {b['course_code']}: {b['assignment_name']}")
    schedule = [{"date": d["date"], "day": d["weekday"], "planned_hours": d["planned_hours"],
                 "capacity": d["capacity"], "blocks": by_day.get(d["date"], [])}
                for d in plan["workload"][:days]]
    return {"source": source, "schedule": schedule, "conflicts": plan["conflicts"],
            "total_planned_hours_14d": plan["total_planned_hours"]}


@mcp.tool(annotations=READ_ONLY)
def what_if_hours(weekday_hours: float, weekend_hours: float) -> dict:
    """Compare the default plan (4h weekdays / 5h weekends) with a different amount of study time.

    Shows how many hours of work would not fit before deadlines in each case.
    """
    ranked, source, now = _ranked()

    def summarize(wd: float, we: float) -> dict:
        p = build_plan(ranked, now, 14, wd, we)
        return {"weekday_hours": wd, "weekend_hours": we,
                "unscheduled_hours": round(sum(c["unscheduled_hours"] for c in p["conflicts"]), 1),
                "at_risk": [c["assignment_name"] for c in p["conflicts"]]}

    base, alt = summarize(4, 5), summarize(weekday_hours, weekend_hours)
    diff = round(base["unscheduled_hours"] - alt["unscheduled_hours"], 1)
    verdict = ("No change in what fits." if diff == 0 else
               f"{abs(diff)}h {'more' if diff > 0 else 'less'} work fits before deadlines.")
    return {"source": source, "current": base, "proposed": alt, "verdict": verdict}


@mcp.tool(annotations=READ_ONLY)
def grade_at_stake(course: str | None = None, days_ahead: int = 14) -> dict:
    """How much of each course grade is due in the next N days (sum of upcoming grade shares)."""
    ranked, source, now = _ranked()
    cutoff = now + timedelta(days=days_ahead)
    totals: dict[str, dict] = {}
    for a in ranked:
        if a.due_at <= cutoff and _match_course(a.course_code, course):
            t = totals.setdefault(a.course_code, {"course": a.course_code, "pct_of_grade_due": 0.0,
                                                  "biggest_item": None, "_max": -1})
            t["pct_of_grade_due"] = round(t["pct_of_grade_due"] + a.grade_share, 1)
            if a.grade_share > t["_max"]:
                t["_max"], t["biggest_item"] = a.grade_share, f"{a.name} ({a.grade_share}%)"
    rows = sorted(totals.values(), key=lambda x: -x["pct_of_grade_due"])
    for r in rows:
        r.pop("_max")
    return {"source": source, "days_ahead": days_ahead, "courses": rows}


# ------------------------------------------------------------------- resource + prompt

@mcp.resource("gator://today", name="today", mime_type="text/markdown",
              description="Today's focus list and study blocks as Markdown.")
def today() -> str:
    ranked, source, now = _ranked()
    plan = build_plan(ranked, now)
    blocks = [b for b in plan["blocks"] if b["date"] == now.date().isoformat()]
    lines = [f"# Today: {now:%A, %B %d}", f"_source: {source}_", "", "## Top priorities"]
    lines += [f"{i}. **{a.name}** ({a.course_code}), score {a.priority:.0f}: {'; '.join(a.reasons)}"
              for i, a in enumerate(ranked[:5], 1)]
    lines += ["", "## Study blocks"]
    lines += [f"- {b['hours']:g}h · {b['course_code']}: {b['assignment_name']}" for b in blocks] or ["- none"]
    return "\n".join(lines)


@mcp.prompt(description="Ask the assistant to plan your week using the Gator tools.")
def plan_my_week(hours_per_night: float = 3) -> str:
    return (f"I can study about {hours_per_night} hours on weeknights. Use whats_next, "
            f"plan_study_time (weekday_hours={hours_per_night}) and what_if_hours to build my plan "
            "for this week. Start with what to do tonight, flag anything at risk, and keep it short.")


def main() -> None:
    mcp.run()  # stdio transport, which Claude Desktop and most MCP clients use


if __name__ == "__main__":
    main()
