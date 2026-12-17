# 🐊 Gator Study MCP

**An MCP server that lets AI assistants plan a University of Florida student's workload.**

Connect it to Claude Desktop, ChatGPT, Cursor or any [Model Context Protocol](https://modelcontextprotocol.io) client, then just ask:

> *"What should I work on tonight?"*
> *"Why is Exam 2 ranked above my case study?"*
> *"I can only do 3 hours on weeknights. Does everything still fit?"*

The assistant calls these tools instead of guessing. Ranking and scheduling come from the tested engine in **[gator-deadline-copilot](https://github.com/shanaviner01-star/gator-deadline-copilot)**, so answers are consistent and explainable, and the LLM's job is only to talk to the student.

## Tools

| Tool | What it answers |
|---|---|
| `whats_next` | Top assignments to do right now, with a 0-100 score and reasons |
| `explain_priority` | The exact math behind one score: urgency, grade impact and workload points |
| `plan_study_time` | A day-by-day plan for your available hours, plus anything that won't fit |
| `what_if_hours` | Compares study-hour options: how much more work fits with X hours/day |
| `grade_at_stake` | How much of each course grade is due in the next N days |
| `get_assignments` | Upcoming work, filterable by course |
| `list_courses` | Active courses, open work and the next deadline |

Also included: a **`gator://today`** resource (today's focus list as Markdown) and a **`plan_my_week`** prompt.

Every tool is marked **read-only**. The server can't submit, edit or delete anything in Canvas.

## Example

From [`docs/demo-output.txt`](docs/demo-output.txt), produced by `examples/demo_session.py` over a real stdio connection:

```json
>>> explain_priority({"assignment": "exam 2 normalization"})
{
  "assignment": "Exam 2: Normalization & Indexing",
  "score": 60.1,
  "rank": "2 of 13",
  "breakdown": {
    "urgency":           { "value": 0.391, "weight": 0.5,  "points": 19.6 },
    "grade_impact":      { "value": 1.0,   "weight": 0.35, "points": 35.0 },
    "workload_pressure": { "value": 0.369, "weight": 0.15, "points": 5.5 }
  }
}
```

So the assistant can say: *"Exam 2 is #2 because it's worth 16.7% of your Database grade. That alone maxes out the grade-impact score, even though it's 4 days away."*

## Quick start

```bash
git clone https://github.com/shanaviner01-star/gator-study-mcp
cd gator-study-mcp
pip install -e ".[dev]"
python examples/demo_session.py     # starts the server and calls 3 tools
python -m pytest                    # 6 end-to-end tests through a real MCP client
```

### Connect to Claude Desktop

Add this to `claude_desktop_config.json` (Settings → Developer → Edit Config), then restart Claude:

```json
{
  "mcpServers": {
    "gator-study": {
      "command": "gator-study-mcp",
      "env": { "CANVAS_TOKEN": "optional: leave out to use the demo semester" }
    }
  }
}
```

Without `CANVAS_TOKEN` it runs on a realistic demo semester, so anyone can try it. With a token (Canvas → Account → Settings → New Access Token) it reads your real UF courses. The token stays in your local config and is only sent to Canvas.

## How it's built

```mermaid
flowchart LR
    U[Student] -->|asks in plain English| A[AI assistant]
    A -->|MCP tool call| S[gator-study-mcp]
    S --> E[gator-deadline-copilot engine<br/>scoring + scheduler]
    E --> C[(Canvas API or demo data)]
    S -->|structured JSON| A
    A -->|explains + recommends| U
```

- **Python MCP SDK** (`MCPServer`, with a fallback for SDK 1.x `FastMCP`), stdio transport
- **Typed tools with docstrings**: the SDK turns signatures into JSON schemas, so the model knows each argument
- **Structured output**: tools return JSON, not prose, so the model can reason over the numbers
- **5-minute cache** so a chat that calls several tools makes one Canvas fetch, not one per call
- **Strict name matching** for `explain_priority`: if nothing matches, it says so and lists the open assignments instead of guessing (a test covers this)
- **End-to-end tests** run a real MCP client against the server in-process

## Why I built it

At [raia](https://raiaai.com) I QA and ship AI agents that use MCP servers and API integrations for clients. This is the same pattern on a problem I live with every semester: give the model good tools and a clear contract, keep the logic deterministic and tested, and let the AI handle the conversation.

---

Built by **Shana Viner** · Information Systems, University of Florida · [LinkedIn](https://www.linkedin.com/in/shanaviner) · Companion project: [Gator Deadline Copilot](https://github.com/shanaviner01-star/gator-deadline-copilot) ([live dashboard](https://gator-deadline-copilot.lovable.app))

Demo data is fictional. Not affiliated with the University of Florida or Instructure.
