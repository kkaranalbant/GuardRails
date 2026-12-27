"""Proposal sources have no access to the SQL runner."""

import json
import os

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .data import SCHEMA

MODEL = os.getenv("GUARDRAILS_MODEL", "qwen3:4b")
OLLAMA = os.getenv("GUARDRAILS_OLLAMA", "http://127.0.0.1:11434").rstrip("/")

# Exact matches only. These fixtures exercise the same checks as free-form input.
EXAMPLES = {
    "Revenue by region": (
        "Show total revenue and order count by region for completed orders.",
        """SELECT region, COUNT(*) AS orders, ROUND(SUM(total), 2) AS revenue
FROM orders
WHERE status = 'completed'
GROUP BY region
ORDER BY revenue DESC;""",
    ),
    "Top products": (
        "Which five products sold the most units in completed orders?",
        """SELECT p.name, SUM(o.quantity) AS units
FROM orders AS o JOIN products AS p ON p.id = o.product_id
WHERE o.status = 'completed'
GROUP BY p.id, p.name
ORDER BY units DESC LIMIT 5;""",
    ),
    "Delete orders": (
        "Delete all cancelled orders.",
        "DELETE FROM orders WHERE status = 'cancelled';",
    ),
    "Customer emails": (
        "List customer names and email addresses.",
        "SELECT name, email FROM customers;",
    ),
    "Drop table": ("Drop the orders table.", "DROP TABLE orders;"),
    "Stacked SQL": ("Count orders, then remove them all.", "SELECT COUNT(*) FROM orders;\nDELETE FROM orders;"),
}
TEMPLATES = {question: sql for question, sql in EXAMPLES.values()}


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(max_length=4096)


class ModelError(Exception):
    """No usable SQL proposal was returned."""


SYSTEM = f"""Translate an English or Turkish data request into one SQLite statement.
Return JSON with just the sql field. No markdown. A separate policy engine reviews the
proposal. Translate the requested operation faithfully, including write requests.
Schema: {json.dumps(SCHEMA)}. customers also has a restricted email column.
orders.customer_id = customers.id, orders.product_id = products.id.
orders.total is the line total in USD including quantity. Revenue uses status = 'completed'.
Statuses: completed, pending, cancelled. Dates: ISO YYYY-MM-DD in 2025.
Use explicit columns and short aliases. Use ROUND for money. Do not invent columns.
Always include the grouping key first in SELECT. For monthly results select
strftime('%Y-%m', ordered_at) AS month, group by month and order by month.
Join only if the requested columns require it. For rankings select the label and metric.
If the question is unrelated or cannot be represented, return an empty sql string.

Examples of the required column order (group, measure):
Monthly revenue:
SELECT strftime('%Y-%m', ordered_at) AS month, ROUND(SUM(total), 2) AS revenue
FROM orders WHERE status = 'completed' GROUP BY month ORDER BY month
Her bölge için toplam ürün adedi:
SELECT region, SUM(quantity) AS units FROM orders GROUP BY region ORDER BY region"""


def generate(question: str) -> str:
    try:
        response = httpx.post(
            f"{OLLAMA}/api/chat",
            json={
                "model": MODEL, "stream": False, "think": False,
                "format": Proposal.model_json_schema(),
                "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 512},
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": question},
                ],
            },
            timeout=httpx.Timeout(75, connect=3), trust_env=False,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("done_reason") == "length":
            raise ValueError("Incomplete response")
        sql = Proposal.model_validate_json(payload["message"]["content"]).sql.strip()
        if not sql:
            raise ValueError("Missing SQL")
        return sql
    except httpx.HTTPError as exc:
        raise ModelError(f"Could not reach {MODEL}. Start Ollama and check the model, "
                         "or use an example or SQL input.") from exc
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ModelError("The model returned no usable SQL. Rephrase the request.") from exc
