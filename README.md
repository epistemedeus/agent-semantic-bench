# agent-semantic-bench

Deterministic Harbor 1.4 and Prime Intellect `verifiers` tasks where **naive HTTP 200 / status-only agents score `0.0`** and rigorous semantic verifiers score `1.0`.

- **Included tasks:** `tasks/` (Harbor 1.4 isolated `-I -S` verifiers) and `verifiers/` (`pyproject.toml` wheel layouts).
- **Use case:** Benchmark LLM agents on silent entity swaps, renamed fields, unit drift, stale payment quotes, and conservation invariants.
- **Custom eval suites:** Need domain-specific deterministic tasks? See [SameDayDesk](https://samedaydesk.com/first-use-report).

MIT License.
