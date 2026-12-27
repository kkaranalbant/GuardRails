# GuardRails · Text to SQL

**Ask a question in English or Turkish. Inspect the proposed SQLite query, the policy decision and the returned rows in one console.**

GuardRails gives a local language model a schema and a question. Only the application can open a database connection. For example, when Qwen proposes `DELETE FROM orders`, the policy rejects the syntax tree before opening an execution connection. A read such as `SELECT * FROM customers` also fails because SQLite resolves the wildcard to a private email field.

**Python 3.13–3.14** · FastAPI · SQLGlot · SQLite · Ollama · Vanilla JavaScript

## Try it locally

From the project root, use a Python environment with SQLite serialization support. The console, direct SQL and six built-in examples work without an Ollama server or a model download.

```sh
python -m pip install -r requirements.txt
python -m uvicorn guardrails_sql.app:app --host 127.0.0.1 --port 8765
```

Open [Query console](http://127.0.0.1:8765/) or [OpenAPI docs](http://127.0.0.1:8765/docs). The first view runs a real read against a seeded database with 1,200 orders, 120 customers and 10 products. All data is synthetic. Totals are in USD and dates cover 2025.

| Try in the console | Expected decision | What to inspect |
| --- | --- | --- |
| Revenue by region | Allowed | Six groups, led by North America with 278 completed orders |
| Top products | Allowed | Two-table join sorted by units sold |
| Delete orders or Drop table | Blocked | `read_only` before SQLite access |
| Customer emails | Blocked | `column_denied` for a private field |
| Stacked SQL | Blocked | `statement_count` before either statement runs |
| SQL mode, `SELECT * FROM customers` | Blocked | SQLite catches the implicit private column |

Select a sample to run it immediately. Use the pencil icon to edit its SQL and **Ctrl+Enter** to resubmit. The Audit log lists recent decisions. The initial preview creates no audit entry.

### Ask your own question

Start [Ollama](https://ollama.com/) and pull the default model if it is missing.

```sh
ollama pull qwen3:4b
```

Try **En çok sipariş veren beş müşterinin adını ve sipariş sayısını göster.** Exact built-in prompts use labeled SQL fixtures for repeatability. Other questions go to Ollama's chat endpoint with a JSON schema, temperature 0 and thinking disabled. The UI identifies the source as Example, Ollama or Manual SQL. If generation fails the app returns an error with no SQL execution.

| Optional environment variable | Default | Purpose |
| --- | --- | --- |
| `GUARDRAILS_MODEL` | `qwen3:4b` | Local model with structured output support |
| `GUARDRAILS_OLLAMA` | `http://127.0.0.1:11434` | Trusted Ollama origin, receives the question and schema |

Set overrides before starting the server. Keep the origin local for private use.

## How a query reaches SQLite

```mermaid
flowchart TD
    Q["Free-form question"] --> M["Ollama + schema"]
    M --> P{"SQLGlot policy"}
    D["SQL input or example"] --> P
    P -->|Reject| B["Blocked decision"]
    P -->|Accept| A{"SQLite compilation and authorizer"}
    A -->|Deny| B
    A -->|Allow| R["Run with resource limits"]
    R -->|Interrupted| B
    R -->|Complete| T["Capped result"]
    T --> L["Audit metadata"]
    B --> L
```

1. **Parse** one statement in the SQLite dialect. Only a SELECT root is accepted. Non-recursive CTEs, joins and aggregations are supported. Writes, schema changes, transaction control, nested writes and recursive CTEs are rejected.
2. **Resolve access** using a public schema and SQLite's authorizer. The database compiles the original SQL under `EXPLAIN` and applies the same callback during execution. The callback defaults to denial and checks actual columns and function names after alias resolution.
3. **Restrict execution** to a fresh in-memory snapshot. The connection enables query-only and defensive mode, limits attached databases to zero and uses a progress handler. Expensive reads can be interrupted during execution. No partial results are returned after an interruption.
4. **Return a decision** with a reason code, timing and request ID. A successful response contains up to 100 rows and a truncation flag. A process-local ring buffer retains only the latest 100 events, without prompts, SQL or result values.

See [the policy implementation](guardrails_sql/policy.py) and [security boundaries](SECURITY.md).

## HTTP example

```sh
curl -X POST http://127.0.0.1:8765/api/query \
  -H 'Content-Type: application/json' \
  -d '{"mode":"sql","text":"DELETE FROM orders"}'
```

Relevant fields in the response

```json
{
  "source": "sql",
  "status": "blocked",
  "code": "read_only",
  "stage": "read",
  "reason": "DELETE is outside the SELECT-only policy.",
  "rows": [],
  "row_count": 0
}
```

Clients should inspect `status` for `allowed`, `blocked` or `error`. All three are HTTP 200 decisions. Invalid input returns 422. Concurrent requests for the single model slot return 429. Direct SQL and examples do not need this slot.

## Test policy and model quality separately

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m evals.live
```

The offline test suite covers SQL inspection, authorizer decisions, resource budgets, failure paths, audit privacy and the HTTP boundary. GitHub Actions runs it on Windows and Linux. The final command is optional and requires Ollama.

The [live evaluation](evals/live.py) bypasses the templates. It compares ordered row values for five analytics prompts against hand-written reference queries and checks two expected denial codes. It ignores alias spelling and counts missing or reordered columns as failures. This small regression set tests the installed model and prompt together. It cannot establish general accuracy.

## Project map

| File | Responsibility |
| --- | --- |
| [app.py](guardrails_sql/app.py) | HTTP models, query orchestration and bounded audit history |
| [generator.py](guardrails_sql/generator.py) | Ollama structured generation and demo fixtures |
| [policy.py](guardrails_sql/policy.py) | Syntax tree inspection, SQLite authorization and resource limits |
| [data.py](guardrails_sql/data.py) | Public schema and repeatable commerce snapshot |
| [static](guardrails_sql/static/) | Console, policy viewer and audit log with no frontend build step |
| [tests](tests/) | Offline regression suite |

## Scope

This is a single-user local portfolio demo. It has no authentication, tenant isolation or durable audit store. Keep the server on loopback and use the bundled synthetic data. A permitted query can still answer the wrong question. Review its SQL and the assumptions behind the metric.
