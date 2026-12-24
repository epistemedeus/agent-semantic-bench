# task-k-x402-bazaar-v2-negotiation (verifiers environment)

Black-box `verifiers`-compatible wrapper around Harbor 1.4 Task K (`x402_bazaar`).
Invokes `harbor_task/tests/test.sh` in an isolated environment without ever exporting candidate `APP_DIR` into the verifier `PYTHONPATH`.
