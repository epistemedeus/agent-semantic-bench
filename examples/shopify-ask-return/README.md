# A 14-day return with the tags removed

> My sale jacket arrived five days ago. It is unworn, but I removed the tags. Can I return it?

In this fictional store, **the tags must still be attached**. A chat bubble that says “Returns are accepted within 14 days” leaves the shopper with the wrong impression. Another renderer shows the right answer and links to a product page. Both cases start with a successful tool call.

Replay the exchange from discovery to the shopper’s screen. The check tells you which step lost the condition or the refund policy link. It runs offline with Node.js 22.14 or newer.

## Try it in a minute

From the repository root, run the following commands.

```sh
cd examples/shopify-ask-return
node cli.mjs demo
node cli.mjs example trimmed | node cli.mjs check -
# Expect buyer_answer_mismatch and exit 1.
node cli.mjs example jacket | node cli.mjs check -
# Expect the complete answer, the refund policy link and exit 0.
```

| What changed | What the shopper gets | Result |
|---|---|---|
| Full answer and matching policy | The tags rule and its source | `match` |
| Shortened text | Only the 14-day window | `buyer_answer_mismatch` |
| Product link alone in the tool reply | No confirmed policy source | `missing_refund_policy` |
| An extra promise reverses the answer | Two conflicting instructions | `answer_changed` |

Use `node cli.mjs example jacket > case.json` for an editable copy. Run `node --test check.test.mjs` to replay the checks.

`check` accepts a JSON file or `-` for stdin. It exits 0 for a match, 1 for a hold and 2 for invalid JSON, unreadable input or incorrect usage. `demo` succeeds when the two positive cases pass and all six negative examples are held.

## What changes on January 15, 2027

Shopify [retires the Storefront policy and FAQ tool](https://shopify.dev/changelog/posts/storefront-mcp-policies-and-faqs-tool-is-being-deprecated-in-favor-of-ucp-mcp-ask-tool). A string parser that works on the [legacy example](https://shopify.dev/docs/agents/catalog/policy-and-faqs-tool) sees an object when it reads the new answer.

| Part | Legacy | [Shopify Ask](https://shopify.dev/docs/agents/ask) |
| --- | --- | --- |
| POST path | `/api/mcp` | `/api/ucp/mcp` |
| Tool | `search_shop_policies_and_faqs` | `ask_business` |
| Arguments | `query`, optional string `context` | `meta`, `ask.query`, optional `ask.ids` and object `ask.context` |
| Under `result.structuredContent` | `answer` string, `sources[]` | `answer.plain`, optional typed `links[]`, `messages[]` |

Check the business profile at `/.well-known/ucp` for `dev.ucp.common.ask` and the MCP endpoint under `dev.ucp.common`. The [agent profile](https://shopify.dev/docs/agents/profiles) must declare Ask too. Put its HTTPS URL in `params.arguments.meta["ucp-agent"].profile` on **both** `tools/list` and `tools/call`. Confirm that the list offers `ask_business` for this profile. Use a hosted profile of your own for an integration. The Shopify draft profile in this example is for testing.

## Connect your own renderer

Save this as `compare.mjs` beside `cli.mjs` and run `node compare.mjs`. Replace the sample renderer with your local function. Capture its final visible answer and citation URL separately. A product can appear first in the link list.

```js
import { check } from './check.mjs'
import { reference } from './examples.mjs'

const c = reference()
const sc = c.call.reply.result.structuredContent
// Show why choosing the first link fails on Shopify's own example.
c.rendered = { answer: sc.answer.plain, source: sc.links[0].url }
console.log(check(c).reason) // buyer_source_mismatch

c.rendered.source = sc.links.find(link => link.type === 'refund_policy')?.url
console.log(check(c).ok) // true
```

To add a regression, start with `example jacket`. Set `expected.ask`, the complete `expected.answer`, a critical substring in `expected.condition`, and the exact `expected.source` from an independent policy example. Keep those fixed while substituting your synthetic test records. Never derive the expected answer from the reply under test.

* `store` is an HTTPS origin without a trailing slash. `agent` and `business` hold the corresponding saved profiles. `profile` names the agent URL.
* `list` and `call` each contain `url`, HTTP `method`, JSON-RPC `request`, numeric HTTP `status` and JSON-RPC `reply`. Use distinct request IDs. To build envelopes, call `listRequest(profile, 1)` and then `callRequest(c, 2)` after filling in the list exchange.
* `project(c)` checks the exchange and returns a candidate `buyer` object or a neutral fallback. `check(c)` also compares `rendered` with the candidate. Supply exactly `{ answer, source }` from your output. A skipped render means upstream evidence already failed. A hold returns fallback copy, never the unverified reply.

| Example | What to fix |
| --- | --- |
| `unlisted` | Check profile version, capability and listing before building the call. |
| `unavailable` | RPC succeeded but Ask reported an error. Offer a store contact path. For HTTP 429, honor [Retry-After](https://shopify.dev/docs/agents/profiles/auth-and-rate-limiting). |
| `ambiguous`, `contradiction` | Compare the full rule against the store's reference. Withhold a yes or no until it matches. |
| `uncited` | Require the expected refund link. A product URL alone cannot substantiate the rule. |
| `trimmed` | Restore the complete exception after formatting. |

## Scope and evidence

`shopify.json` saves Shopify's Ask page requests and structured response excerpt plus its [example profile](https://shopify.dev/ucp/agent-profiles/examples/draft/ask.json). `reference` uses that illustrative 30-day policy. The outer response, business profile, tool listing, renderer and jacket cases are local mocks. Run `node --test check.test.mjs` from the extracted package.

This regression check requires matching profile versions (`2026-08-25` or `draft`), one page of discovery, HTTP 200, the documented request shape, no outstanding UCP messages, exact answer wording and one same-origin refund policy matching the expected URL. These are intentionally strict test choices. Valid paraphrases, alternate domains and harmless extra fields can require a new case. Shopify can return an answer without any policy link. The check cannot establish policy truth, validate every schema field or assess a live store.

Use synthetic inputs only. The examples support up to ten numeric product, variant or collection GIDs and a limited context object (`address_country`, `address_region`, `language`, `currency`, `intent`). Leave out cart identifiers, customer details and credentials. No requests leave the process and no return is started.
