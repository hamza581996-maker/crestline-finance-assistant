"""Core logic for the Crestline Finance Assistant (no Streamlit here, so it can be tested on its own).

Flow: question -> prompt with schema + glossary + checked examples -> LLM writes ONE SQL query
-> safety check (read-only, one statement, known tables only) -> run on SQLite -> table + chart hint.
"""
import json
import re
import sqlite3
from pathlib import Path

import pandas as pd

DATA = Path(__file__).parent / "data"
MAX_ROWS = 500

# ---------------------------------------------------------------- database
def build_db() -> sqlite3.Connection:
    """Load the cleaned star schema (output of the ETL) into an in-memory SQLite database."""
    con = sqlite3.connect(":memory:", check_same_thread=False)
    tables = {
        "fact_ledger": "fact_ledger.csv",
        "fact_budget": "fact_budget.csv",
        "dim_date": "dim_date.csv",
        "dim_branch": "dim_branch.csv",
        "dim_account": "dim_account.csv",
    }
    for name, file in tables.items():
        df = pd.read_csv(DATA / file)
        if name == "dim_account":
            df = df.rename(columns={"group": "account_group"})  # GROUP is a SQL keyword
        df.to_sql(name, con, index=False)
    con.execute("PRAGMA query_only = ON")  # second safety layer: the connection cannot write
    return con


ALLOWED_TABLES = {"fact_ledger", "fact_budget", "dim_date", "dim_branch", "dim_account"}

# ---------------------------------------------------------------- semantic layer
SCHEMA = """
Tables (SQLite):
- fact_ledger(entry_id, date_key INTEGER YYYYMMDD, branch TEXT, account TEXT, amount REAL)
  One row = one actual ledger entry in PKR. Amounts are always positive; whether it is income or cost
  comes from dim_account.type.
- fact_budget(date_key INTEGER = first day of month YYYYMM01, branch TEXT, account TEXT, budget_amount REAL)
  One row = the monthly budget for one branch and one account, in PKR.
- dim_date(date_key, date TEXT 'YYYY-MM-DD', year INTEGER, quarter TEXT 'Q1'..'Q4', month_no INTEGER,
  month TEXT 'Jan'.., year_month TEXT 'YYYY-MM', month_start TEXT 'YYYY-MM-01')
- dim_branch(branch, region)  -- branches: Lahore, Karachi, Islamabad, Faisalabad, Multan
- dim_account(account, type 'Revenue'|'Expense', account_group, product_line, sort_order)
  accounts: Interest Income - Personal, Interest Income - SME, Advisory Fees, Insurance Commission (Revenue);
  Staff Costs, Rent & Utilities, Marketing, IT & Systems, Loan Loss Provision (Expense)
Joins: fact_*.date_key = dim_date.date_key; fact_*.branch = dim_branch.branch; fact_*.account = dim_account.account.
Data covers Jan 2025 to Nov 2026 (2026 is year to date). Currency: Pakistani rupees (PKR).
"""

GLOSSARY = """
Business definitions (always follow these exactly):
- Revenue = SUM(fact_ledger.amount) where dim_account.type = 'Revenue'.
- Expenses / costs = SUM(fact_ledger.amount) where dim_account.type = 'Expense'.
- Net profit = Revenue - Expenses. Use SUM(CASE WHEN type='Revenue' THEN amount ELSE -amount END).
- Profit margin = Net profit / Revenue (show as a percentage, rounded to 1 decimal).
- Budget net profit = budget revenue - budget expenses, from fact_budget joined to dim_account the same way.
- Profit vs budget = actual net profit - budget net profit, for the SAME branches and months.
  When comparing a period, only include months that exist in the actuals (2026 has no December).
- Loan loss provision = the account 'Loan Loss Provision' (an expense; a rise means more bad loans).
- "This year" = 2026, "last year" = 2025. Months are calendar months.
- Round money to whole rupees unless asked otherwise.
"""

EXAMPLES = [
    {
        "q": "What was total revenue by year?",
        "sql": """SELECT d.year, ROUND(SUM(f.amount)) AS revenue
FROM fact_ledger f
JOIN dim_account a ON f.account = a.account
JOIN dim_date d ON f.date_key = d.date_key
WHERE a.type = 'Revenue'
GROUP BY d.year ORDER BY d.year;""",
        "chart": "bar",
    },
    {
        "q": "Net profit and margin by branch in 2026",
        "sql": """SELECT f.branch,
       ROUND(SUM(CASE WHEN a.type='Revenue' THEN f.amount ELSE -f.amount END)) AS net_profit,
       ROUND(100.0 * SUM(CASE WHEN a.type='Revenue' THEN f.amount ELSE -f.amount END)
             / SUM(CASE WHEN a.type='Revenue' THEN f.amount END), 1) AS margin_pct
FROM fact_ledger f
JOIN dim_account a ON f.account = a.account
JOIN dim_date d ON f.date_key = d.date_key
WHERE d.year = 2026
GROUP BY f.branch ORDER BY net_profit DESC;""",
        "chart": "bar",
    },
    {
        "q": "Monthly loan loss provision for Multan",
        "sql": """SELECT d.year_month, ROUND(SUM(f.amount)) AS loan_loss_provision
FROM fact_ledger f
JOIN dim_date d ON f.date_key = d.date_key
WHERE f.account = 'Loan Loss Provision' AND f.branch = 'Multan'
GROUP BY d.year_month ORDER BY d.year_month;""",
        "chart": "line",
    },
    {
        "q": "Profit vs budget by branch for 2026",
        "sql": """WITH actual AS (
  SELECT f.branch, SUM(CASE WHEN a.type='Revenue' THEN f.amount ELSE -f.amount END) AS net_profit
  FROM fact_ledger f JOIN dim_account a ON f.account = a.account
  JOIN dim_date d ON f.date_key = d.date_key
  WHERE d.year = 2026 GROUP BY f.branch),
months AS (SELECT DISTINCT d.month_start FROM fact_ledger f JOIN dim_date d ON f.date_key = d.date_key WHERE d.year = 2026),
budget AS (
  SELECT b.branch, SUM(CASE WHEN a.type='Revenue' THEN b.budget_amount ELSE -b.budget_amount END) AS budget_net_profit
  FROM fact_budget b JOIN dim_account a ON b.account = a.account
  JOIN dim_date d ON b.date_key = d.date_key
  WHERE d.month_start IN (SELECT month_start FROM months) GROUP BY b.branch)
SELECT actual.branch, ROUND(actual.net_profit) AS net_profit, ROUND(budget.budget_net_profit) AS budget_net_profit,
       ROUND(actual.net_profit - budget.budget_net_profit) AS vs_budget,
       ROUND(100.0 * (actual.net_profit - budget.budget_net_profit) / ABS(budget.budget_net_profit), 1) AS vs_budget_pct
FROM actual JOIN budget ON actual.branch = budget.branch
ORDER BY vs_budget_pct;""",
        "chart": "bar",
    },
]

RULES = """
You write ONE SQLite SELECT query (a WITH ... SELECT is fine) that answers the manager's question.
Rules:
- Read-only: never INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, ATTACH, PRAGMA.
- Use only the tables and columns listed. Follow the business definitions exactly.
- Give columns clear snake_case names. Order results sensibly. Return at most 500 rows.
- If the question cannot be answered from this data, set sql to null and explain why in "explanation".
Reply with JSON only, no markdown:
{"sql": "...", "explanation": "one plain-English sentence saying what the query measures and any assumption",
 "chart": "bar" | "line" | "none"}
"""


def build_prompt(question: str) -> str:
    ex = "\n\n".join(
        f"Question: {e['q']}\nAnswer: " + json.dumps({"sql": e["sql"], "explanation": "...", "chart": e["chart"]})
        for e in EXAMPLES
    )
    return f"{RULES}\n{SCHEMA}\n{GLOSSARY}\nChecked examples:\n{ex}\n\nQuestion: {question}\nAnswer:"


# ---------------------------------------------------------------- safety
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum|reindex|truncate)\b", re.I
)


def check_sql(sql: str) -> str:
    """Return a cleaned, safe SQL string or raise ValueError with a plain reason."""
    if not sql or not sql.strip():
        raise ValueError("No query was produced.")
    s = sql.strip().strip("`")
    s = re.sub(r"^sql\s*", "", s, flags=re.I).strip()
    s = s.rstrip(";").strip()
    if ";" in s:
        raise ValueError("Only one SQL statement is allowed.")
    if not re.match(r"^(select|with)\b", s, re.I):
        raise ValueError("Only SELECT queries are allowed.")
    if FORBIDDEN.search(s):
        raise ValueError("The query tried to change data, which is not allowed.")
    names = set(re.findall(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)", s, re.I))
    ctes = set(re.findall(r"(?:with|,)\s*([a-z_][a-z0-9_]*)\s+as\s*\(", s, re.I))
    unknown = {n.lower() for n in names} - ALLOWED_TABLES - {c.lower() for c in ctes}
    if unknown:
        raise ValueError(f"Unknown table(s): {', '.join(sorted(unknown))}.")
    return s


def run_sql(con: sqlite3.Connection, sql: str) -> pd.DataFrame:
    safe = check_sql(sql)
    return pd.read_sql_query(f"SELECT * FROM ({safe}) LIMIT {MAX_ROWS}", con)


# ---------------------------------------------------------------- LLM reply parsing
def parse_reply(text: str) -> dict:
    """Pull the JSON object out of the model's reply (tolerates ```json fences or extra text)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I | re.S)
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("The AI reply was not in the expected format.")
    data = json.loads(t[start:end + 1])
    return {
        "sql": data.get("sql"),
        "explanation": data.get("explanation", ""),
        "chart": data.get("chart", "none") if data.get("chart") in ("bar", "line", "none") else "none",
    }


def ask(question: str, llm, con: sqlite3.Connection) -> dict:
    """llm: a function taking a prompt string and returning the model's text."""
    reply = parse_reply(llm(build_prompt(question)))
    if not reply["sql"]:
        return {**reply, "df": None, "error": None}
    try:
        df = run_sql(con, reply["sql"])
        return {**reply, "df": df, "error": None}
    except Exception as e:  # noqa: BLE001 - shown to the user in plain words
        return {**reply, "df": None, "error": str(e)}
