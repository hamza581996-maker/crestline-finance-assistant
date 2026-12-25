"""Tests: run with  python -m pytest -q   (or  python test_assistant.py)."""
import json
import assistant as A

con = A.build_db()

def test_examples_run_and_match_known_totals():
    for e in A.EXAMPLES:
        df = A.run_sql(con, e["sql"])
        assert len(df) > 0, e["q"]
    rev = A.run_sql(con, A.EXAMPLES[0]["sql"])
    assert round(rev["revenue"].sum() / 1e6, 1) == 2162.6      # matches the Power BI card
    multan = A.run_sql(con, A.EXAMPLES[2]["sql"]).set_index("year_month")["loan_loss_provision"]
    assert multan["2026-06"] > 1.7 * multan["2026-05"]          # the Multan jump is visible
    vb = A.run_sql(con, A.EXAMPLES[3]["sql"])
    assert vb.iloc[0]["branch"] == "Multan"                      # worst vs budget

def test_overall_margin_and_vs_budget():
    m = A.run_sql(con, """SELECT ROUND(100.0*SUM(CASE WHEN a.type='Revenue' THEN f.amount ELSE -f.amount END)
        / SUM(CASE WHEN a.type='Revenue' THEN f.amount END),1) AS m
        FROM fact_ledger f JOIN dim_account a ON f.account=a.account""")
    assert m["m"][0] == 46.5

def test_guard_blocks_writes_and_tricks():
    bad = ["DELETE FROM fact_ledger", "DROP TABLE dim_date", "SELECT 1; DROP TABLE x",
           "PRAGMA table_info(fact_ledger)", "SELECT * FROM sqlite_master", "ATTACH 'x.db' AS y",
           "UPDATE fact_ledger SET amount=0"]
    for q in bad:
        try:
            A.check_sql(q); raise AssertionError("not blocked: " + q)
        except ValueError:
            pass

def test_guard_allows_normal_queries():
    assert A.check_sql("```sql\nSELECT branch FROM dim_branch;\n```").lower().startswith("select")
    A.check_sql(A.EXAMPLES[3]["sql"])  # CTEs are fine
    A.run_sql(con, "SELECT REPLACE(branch,'a','A') AS b FROM dim_branch")

def test_connection_is_read_only():
    try:
        con.execute("DELETE FROM dim_branch"); raise AssertionError("write allowed")
    except Exception as e:
        assert "readonly" in str(e).lower() or "query_only" in str(e).lower() or "attempt to write" in str(e).lower()

def test_parse_reply_and_ask_with_fake_llm():
    reply = '```json\n' + json.dumps({"sql": A.EXAMPLES[1]["sql"], "explanation": "x", "chart": "bar"}) + '\n```'
    out = A.ask("profit by branch 2026", lambda p: reply, con)
    assert out["error"] is None and len(out["df"]) == 5
    out2 = A.ask("weather?", lambda p: '{"sql": null, "explanation": "Not in the data.", "chart": "none"}', con)
    assert out2["df"] is None and "Not in" in out2["explanation"]
    out3 = A.ask("bad", lambda p: '{"sql": "DELETE FROM fact_ledger", "explanation": "", "chart": "none"}', con)
    assert out3["error"]

def test_prompt_contains_glossary_and_examples():
    p = A.build_prompt("anything")
    assert "Net profit = Revenue - Expenses" in p and "Loan Loss Provision" in p

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
