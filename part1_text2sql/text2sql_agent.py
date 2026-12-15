"""
Part 1 - Text-to-SQL agent (follows the dev.to tutorial
"How to Build a Text-to-SQL Agent with Python in 10 Minutes").

Fixes w.r.t. the original article:
  * the system prompt no longer says "return ONLY the SQL" - the agent must
    call the tool and then answer in natural language;
  * queries starting with WITH (CTEs) are allowed, writes are blocked;
  * triple-quote escapes are fixed.

Run:
    export OPENAI_API_KEY=...            # or any other provider, see ../common_model.py
    python part1_text2sql/text2sql_agent.py
"""
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from pydantic_ai import Agent, ModelRetry, RunContext

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common_model import get_model  # noqa: E402


# ---------------------------------------------------------------- database
def make_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute(
        """CREATE TABLE employees (
               id INTEGER PRIMARY KEY,
               name TEXT,
               department TEXT,
               salary INTEGER,
               hire_date TEXT)"""
    )
    conn.executemany(
        "INSERT INTO employees VALUES (?,?,?,?,?)",
        [
            (1, "Alice", "Engineering", 120000, "2020-03-15"),
            (2, "Bob", "Engineering", 105000, "2021-07-01"),
            (3, "Carol", "Marketing", 85000, "2019-11-20"),
            (4, "Dave", "Sales", 90000, "2022-01-10"),
            (5, "Eve", "Sales", 95000, "2018-05-30"),
        ],
    )
    conn.commit()
    return conn


@dataclass
class Deps:
    conn: sqlite3.Connection


SYSTEM_PROMPT = """You are a SQL assistant that answers questions about a company database.

Database (SQLite):
  employees(id INTEGER PRIMARY KEY, name TEXT, department TEXT,
            salary INTEGER, hire_date TEXT  -- format YYYY-MM-DD)

Procedure:
1. Write ONE read-only SQLite SELECT query for the user's question.
2. Execute it with the `run_query` tool. Never invent data - every fact in
   your answer must come from a query result.
3. If the tool reports an error or the result is clearly wrong/empty,
   fix the query and try again.
4. Finally answer in plain English and show the SQL you used.
"""

agent = Agent(get_model(), deps_type=Deps, system_prompt=SYSTEM_PROMPT, retries=3,
              defer_model_check=True)

WRITE_RE = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|pragma)\b", re.I)


@agent.tool
def run_query(ctx: RunContext[Deps], sql_query: str) -> str:
    """Execute a read-only SQL query against the employees database and return the rows."""
    q = sql_query.strip().rstrip(";")
    if not re.match(r"^\s*(select|with)\b", q, re.I) or WRITE_RE.search(q):
        raise ModelRetry("Only read-only SELECT (or WITH ... SELECT) queries are allowed.")
    try:
        cur = ctx.deps.conn.execute(q)
    except sqlite3.Error as e:
        raise ModelRetry(f"SQLite error: {e}. Fix the query and try again.")
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    if not rows:
        return "Query returned 0 rows."
    lines = [" | ".join(cols)] + [" | ".join(map(str, r)) for r in rows]
    return "\n".join(lines)


def main():
    deps = Deps(make_db())
    questions = sys.argv[1:] or [
        "What is the average salary per department?",
        "Who was hired most recently?",
        "How many employees earn more than 100k?",
    ]
    for q in questions:
        result = agent.run_sync(q, deps=deps)
        print(f"\nQ: {q}\nA: {result.output}")


if __name__ == "__main__":
    main()
