# Crestline Finance Assistant

Ask a finance dataset questions in plain English. An AI model writes the SQL using agreed business
definitions (a glossary plus checked example queries), the app checks the query is read-only,
runs it, and shows the answer as a table and chart together with the exact SQL.

**Sample project with fictional data**: Crestline Capital, a made-up financial services firm with
5 branches, monthly actuals and budget from Jan 2025 to Nov 2026 (PKR). The data comes from the
cleaned star schema of a companion Power BI project.

## How accuracy is protected
- Semantic layer: schema notes, a business glossary (revenue, net profit, margin, budget variance)
  and checked example queries are sent with every question.
- Safety: one SELECT statement only, known tables only, no write keywords, and a read-only database
  connection. Results capped at 500 rows.
- Transparency: every answer shows the SQL it ran.
- Tests: `python test_assistant.py` checks the examples against known totals and the safety rules.

## Run it
```
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   (then paste your Gemini key)
streamlit run app.py
```
