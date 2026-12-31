# Did the right journal get stamped?

A shopper switches from Moss to Clay, enters LYN and gets a confirmation. **What did the store send to the cart?** The browser can show the same message with the right variant, the previous one or two conflicting instructions.

[Pick the correct request in a browser](https://tradeoff.epistemedeus.workers.dev/shopify-cart#order-check) or replay the fictional shop below. The replay removes the old loader while leaving the shared script available. It checks the variant, quantity and engraving together.

![Both product screens confirm FOX. Removing the legacy entry exposes a missing stamp when the embed targets a retired element.](contrast.webp)

## Run

From the repository root, open `examples/cart-stamp/`. Use Node 22, npm and installed Chrome or Chromium. The first command downloads only the locked Playwright Core dependency. The browser replay uses a reserved .invalid origin, fresh contexts, offline routing and no service workers. No server is needed.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run check
node replay.mjs
```

In the commands below, replace `RUN` with the directory printed by the replay. Open the printed `replay-XXXXXX/proof.html` beside its PNGs. Select **Swap**, then **Stable parent**. Both switch from Moss (4107) to Clay (4108) before entering BAY. Compare the finish, hidden form ID and engraving at submit with the actual line sent. Both screens can show a stamp even when the legacy script alone supplies it. Choose **Block shared URL** on Stable parent to see why blocking a shared asset can break the replacement too. Expand the request records. For a portable four-panel image and an independent read of raw POSTs, replace RUN with the printed directory.

```sh
node contrast.mjs RUN
node audit.mjs RUN/evidence.json
node reuse.mjs RUN/fit/receipt.json main.json
node reuse.mjs RUN/fit/receipt.json republished.json
```

The final command should exit 2 with HOLD. A new MAIN invalidates even an active replacement. The same happens on an edit to the recorded state or source. The check compares local inputs only. No file can establish that the supplied state is fresh.

Try the missing-stamp case first.

```sh
node replay.mjs stale
```
Expect exit 2, stamped lines 1 then 0, with one POST each. Try `node replay.mjs fit` for exit 0. A named run exits 2 on HOLD. A suite run (also `npm test`) includes deliberate holds. It runs `audit.mjs` against the seven supplied cases automatically. Exit 0 means their expected outcomes matched, including the expected failures. Exit 1 means a regression or run error. Keep the original seven files unchanged and run adaptations by name. The suite audit does not cover named trials. Treat errors, missing output or unsupported browsers as inconclusive. If necessary, set the installed executable path in `probe.mjs`. Only the recorded Linux Chrome build was tested.

## What to inspect

- In the run directory compare `fit/both.html` and `fit/cut.html` as text. Only a JSON member disappears. Both leave the embed, shared asset and neighboring character counter alone. These are response bodies for the runner, not standalone product pages.
- `desk.html` is the theme. A head script and a dynamic legacy loader share `stamp.js`. The theme still submits a plain item when no handler claims the form. `probe.mjs` captures and echoes the request without inventing properties. It also serves a replacement section on a variant change.
- `trace.mjs` uses a non-pausing Chrome logpoint at classic script entry. It joins the element's scope and compiled script ID to the cart initiator stack, then checks executed source with V8 coverage. IDs are local to each page. No application test events. Reversed repeats of both and cut omit coverage and the logpoint.
- `contracts.mjs` requires one trusted Add click, one correct POST, one correct unit, the visible receipt and the embed caller in both and cut. Legacy alone must reproduce the feature. Neither must give a plain add. The block arm demonstrates URL interference. Missing attribution, invalid controls or divergent repeats hold. A cut can work while coexistence fails.
- Each case keeps HTML, screenshots, raw POSTs, callers, checksums and repeats. `audit.mjs` checks the supplied suite separately from the classifier. `main.json` is a projected, synthetic MAIN plus nested extension record. The runner reads it before and after, checks the exact active head embed and placement, and binds the recipe and source to each receipt.

## Adapt one path at a time

Run these editable cases separately. Both request LYN on Clay.

```sh
node replay.mjs lost
node replay.mjs lyn
```

Expect HOLD (2) on `lost`. Replacing the product section removes the listener on `#sheet`. The theme still sends one item, with empty properties. Expect EXACT (0) on `lyn`. Delegation on `#counter` survives. The precise expected request is `{"items":[{"id":4108,"quantity":1,"properties":{"Stamp":"LYN"}}]}`. The response is a local echo. Even a second engraving property fails this single-property contract.

Copy `cases/lyn.json` to `cases/trial.json`, change the stamp to three uppercase letters and run `node replay.mjs trial`. Use `"change":true` with variant 4108, or omit change and use 4107. A contradictory recipe exits 3 (INPUT) before Chrome starts. A valid recipe with a stale form or wrong POST exits 2. Inspect `submits` and `posts` in the proof. To reproduce a stale form in a disposable copy, insert this line immediately after the section replacement in `desk.html` and rerun `lyn`.

```js
document.querySelector('input[name=id]').value = '4107'
```

The receipt still says LYN. The selected finish is 4108 but the form and request carry 4107. Restore the original file before the next trial.

For another app, recreate its owned producer and consumer in a new synthetic fixture. Replace the precise list transform, selectors, caller identification, action and expected wire contract together. Preserve neighboring entries, compare the document diff and demand an independent negative control. Keep all routes local. Never paste storefront captures, credentials or customer data. Unknown producers or async boundaries need new attribution evidence. Never generalize this selector or JSON list format to Shopify HTML.

See PROVENANCE.md for scope and sources. No run is permission to remove anything.
