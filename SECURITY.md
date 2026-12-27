# Security boundaries

## Trust model

The application controls the database image, schema, permitted functions, configuration and Python code. Questions, manual SQL and model output are untrusted. The model receives a schema and question and has no database tool. Template matches use exactly the same runner as other proposals.

The console is for one local user. Keep the service on loopback. The API restricts Host values and checks JSON requests. Anyone who can reach the service locally can read the demo and view the process-wide audit log. No authentication or per-user authorization is implemented.

## Controls and residual risks

| Concern | Control | Remaining limit |
| --- | --- | --- |
| Destructive statements | SELECT-only syntax tree, SQLite authorizer, query-only connection, fresh in-memory database | The policy supports a deliberately small SQLite subset |
| Private fields | Public column allowlist at compilation and a private synthetic customer email field | No row-level access control or inference protection |
| Model errors | Structured response validation, no execution on malformed output | Valid SQL may compute a misleading answer |
| Resource use | 4,096 SQL bytes, 250 AST nodes, six table references, 32 columns, 100 returned rows | Row limits alone do not bound aggregation or sorting work |
| Runtime | Progress checks every 1,000 SQLite VM instructions with a 500,000-step budget and 0.5-second deadline | Cooperative interruption excludes model generation and SQLGlot parsing. No hard process memory limit |
| Privacy | Audit events omit question text, SQL and rows | Browser state, local runtime diagnostics and model server logs have separate retention behavior |

The runtime uses exact original SQL for SQLite preparation and execution. SQLGlot is an early filter. It cannot guarantee that SQLite interprets every input equivalently. SQLite independently authorizes operations while compiling each statement. The file-backed databases of the host are outside this demo's supported scope.

## Before adapting to real data

Introduce a separately provisioned read-only database identity, narrowly scoped views, authentication, tenant-aware permissions, request-size and rate limits, isolated workers with hard resource limits and a reviewed audit retention policy. Rebuild the checks for the target database dialect and test that database's actual permission model. Keep secrets and customer records out of model prompts.

## Implementation references

- [SQLite compile-time authorization callbacks](https://sqlite.org/c3ref/set_authorizer.html)
- [SQLite query-only mode](https://sqlite.org/pragma.html#pragma_query_only)
- [SQLite progress callbacks](https://sqlite.org/c3ref/progress_handler.html)
- [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
