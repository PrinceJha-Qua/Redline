# Connect Redline to your AI tool

Language models invent case citations. Redline gives a model two things it lacks:
- a check it cannot argue with: every citation is looked up in a database of US case law
- a source of real authority to cite instead of memory

In our agent experiment (`docs/BENCHMARK.md`), Claude Sonnet drafting with Redline's check and
`find_authority` produced **0 of 72 briefs** with a provably wrong citation. With no help it was 4 of
72; told to verify every citation, 5 of 72. Claude Haiku: 6 of 72 with no help, 4 of 72 told to verify,
**0 of 72** with Redline. The samples are small (p = 0.25 against "told to verify"), so read them as a
direction, not a proof.

Redline offers the same operations three ways:

| | for | how |
|---|---|---|
| **MCP** | Claude Code, Claude Desktop, Cursor, any MCP client | `redline mcp` (stdio) or `https://<host>/mcp/` (HTTP) |
| **HTTP API + OpenAPI** | ChatGPT custom GPTs, agent frameworks, scripts | `https://<host>/api/...`, schema at `/openapi.json` |
| **Skill / instructions** | telling the model *when* to call the tools | `.claude/skills/cite-check/SKILL.md` |

The tools:

| tool | what it does |
|---|---|
| `check_citations` | every citation in a text: verdict, evidence, good-law status, repair suggestions; optional `as_of` filing date. Also compares each quotation with the opinion it is credited to, and its page with the page cited ([how](QUOTES.md)) |
| `table_of_authorities` | the authorities a brief cites, with pages when the text has page breaks, and what is wrong with a table already in it |
| `find_authority` | real cases for a proposition, described in the words of the courts that cited them |
| `related_authority` | good-law cases courts cite together with yours |
| `what_if_overruled` | overrule a Supreme Court case hypothetically (rolled back) and see what relies on it |
| `get_case`, `search_cases`, `coverage` | look up cases and what the store holds |
| `court_ai_rules` | the AI disclosure and certification rules on file for a court and judge, with the wording and the official link |

Run Redline locally (`make setup && make run`) and your text never leaves your machine. Point the tools
at a hosted copy instead, and the text goes to that server.

## Claude Code

```bash
# local (stdio): from the Redline checkout
claude mcp add redline -- "$PWD/.venv/bin/redline" mcp
# or a hosted copy (HTTP)
claude mcp add --transport http redline https://<host>/mcp/
# teach it when to check: copy the skill into your project
mkdir -p .claude/skills && cp -r /path/to/Redline/.claude/skills/cite-check .claude/skills/
```

Inside the Redline repository, Claude Code finds the server through `.mcp.json` and the skill through
`.claude/skills/`, with no setup.

## Claude Desktop

Settings → Developer → Edit Config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "redline": { "command": "/absolute/path/to/Redline/.venv/bin/redline", "args": ["mcp"] }
  }
}
```

Restart Claude Desktop. Then ask: *"Draft the argument, then check every citation with Redline and fix
what it flags."*

## Cursor

`~/.cursor/mcp.json` (or `.cursor/mcp.json` in a project):

```json
{ "mcpServers": { "redline": { "command": "/absolute/path/to/Redline/.venv/bin/redline", "args": ["mcp"] } } }
```

## ChatGPT (custom GPT with Actions)

Needs a hosted copy over HTTPS, started with `REDLINE_PUBLIC_URL=https://<host>` so the schema names
its own server.

1. ChatGPT → Explore GPTs → Create → Configure → **Actions → Create new action → Import from URL**:
   `https://<host>/openapi.json`. Authentication: none.
2. Paste into **Instructions** the four steps of `.claude/skills/cite-check/SKILL.md`. The actions are
   named `check` (for `check_citations`), `authority` (for `find_authority`), `related`, `what_if`,
   `case`, `search` and `coverage`.
3. Ask it to draft and check a brief. It calls `POST /api/check` and reads the verdicts.

## Any agent or script (HTTP)

```bash
curl -s -X POST https://<host>/api/check -H 'Content-Type: application/json' \
  -d '{"text": "Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019).", "as_of": 2023}'
```

```python
import httpx
r = httpx.post("http://127.0.0.1:8000/api/check", json={"text": draft}).json()
bad = [c for c in r["citations"] if c["verdict"] == "FABRICATED" or c.get("status") == "overruled"]
```

**The loop that works:** draft → `check_citations` → replace every FABRICATED citation (use the repair
or `find_authority`) → drop or re-source overruled authority → check again → report what was not
checked (UNVERIFIABLE) to the human.

## Files, not just text

```bash
redline markup brief.docx            # -> brief.redline.docx: tracked changes and comments, open in Word
curl -F file=@brief.docx https://<host>/api/markup -o brief.redline.docx
```

A fabricated citation becomes a tracked deletion, with the real case inserted when exactly one exists.
Every flagged citation gets a comment that starts "Redline:" and carries the evidence. `.md` and
`.txt` work too.

## In the browser: Redline Lens

The extension in `extension/` marks every case citation on any page, including ChatGPT and Claude
answers as they stream. See `extension/README.md`.
