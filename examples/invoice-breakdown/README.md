# Two invoices pass. Which matches the order?

An order totals €69.49, including €5.29 in VAT. The two XML exports agree on both numbers. They disagree about **which tax rate the last cent belongs to**.

| Compare the saved amounts | 7% group | 19% group | Total VAT | Gross | Base checks |
| --- | ---: | ---: | ---: | ---: | --- |
| Source order, sum of rounded line taxes | 4.01 | 1.28 | 5.29 | 69.49 | |
| [UBL](split_partial.ubl.xml) | 4.02 | 1.27 | 5.29 | 69.49 | Pass |
| [CII](split_partial.cii.xml) | 4.01 | 1.28 | 5.29 | 69.49 | Pass |
| [Corrected UBL for this order](split_source.ubl.xml) | 4.01 | 1.28 | 5.29 | 69.49 | Pass |

## Check it in a minute

Ask an agent to compare the two exports against the **source**, identify the first discrepancy by tax rate and explain whether the payment changes. Then give it the corrected UBL. It should clear the discrepancy without changing the order or recording a second payment.

The source is `stock.split.lines` in [evidence.json](evidence.json). Sum the fourth field for each rate in the second field. The 7% lines contribute €1.22 + €1.35 + €1.18 + €0.26. The 19% lines contribute €1.20 + €0.08. The €64.20 net and €69.49 prepayment stay fixed.

```sh
diff -u split_partial.ubl.xml split_source.ubl.xml
```

Expect two changed `TaxAmount` elements under `TaxSubtotal`. A gross-only check misses both. Compare a [one-rate failure](partial_rows.ubl.xml) and its [recovery](single_source.ubl.xml). That failure also breaks the equation for gross and triggers BR-CO-15.

## Where the difference came from

We replayed the [public test order](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/issues/1788) with two separate shipping rows. In temporary copies, the shared totals and CII read the rounded row taxes while UBL kept its original tax calculation. This **simulates an incomplete change** to the exporter. A second control rounds each group's raw tax sum once. On this order it produces the same UBL bytes as the original calculation.

Both XML documents in the pair pass their schema and the [base EN 16931 checks, release 1.3.17](https://github.com/ConnectingEurope/eInvoicing-EN16931/releases/tag/validation-1.3.17). Those checks see one document at a time. They have no access to the originating order. [Results for all 32 files](evidence.json) include six intentional rejections. [Technical notes](results.md) explain the controls and what changed in each one.

These are fictional data and diagnostic variations of the handlers. The test checks software behavior with rounding at subtotal disabled. It does not establish which rounding policy applies to another order or how a particular receiving network will process it.

## Replay

From this example folder, copy `sources.py`, `export.php` and `grade.py` into a fresh directory. Use Python 3.12, PHP CLI 8.3, curl and gh with read access to public repositories. The tested versions were Python 3.12.3 and PHP 8.3.6. Run from that directory. Only setup needs network access.

```sh
python3 -m venv venv
venv/bin/python -m pip install saxonche==12.9.0 lxml==5.4.0
venv/bin/python sources.py
```

The next command works offline. An optional first argument supplies the path to PHP.

```sh
venv/bin/python grade.py
```

Expect 32 verified documents and exit 0, including six deliberately rejected documents. The runner checks input SHA256 values before use. Inspect observed/ for XML, full Saxon SVRL and evidence.json. A fresh replay here produced identical evidence. Different library versions may change serialization or version fields. The supplied evidence records source paths, hashes, pins, raw rows, stock groups, signed VAT differences in cents, schema and rule verdicts, and exact failed assertion locations. The result key ubl.split refers to observed/split.ubl.xml. Rate order is 7%, then 19% when present. A null rounding value means the element is absent.

## What runs

* sources.py retrieves pinned files via gh api, the [OASIS UBL 2.1 package](https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip) and the D16B schemas packaged in [ph-cii-d16b 10.1.0](https://repo.maven.apache.org/maven2/com/helger/cii/ph-cii-d16b/10.1.0/). It extracts XSDs only from the archives. No JAR code runs. Upstream materials remain separate, including the EUPL 1.2 validation artefacts, GPL plugin and WooCommerce sources and Apache 2.0 schema package. No upstream sample invoice is needed.
* export.php runs WooCommerce product and shipping item setters and getters, formatting and NumberUtil, plus original plugin grouping, UBL TaxTotal and LegalMonetaryTotal handlers and CII trade tax and monetary summation methods. It supplies in-memory base item storage, a mock paid order, document, settings, metadata utilities and pass-through filters. Rounding mode is fixed to tax-inclusive half down, precision six internally and two for EUR, subtotal rounding off. Only positive standard-rated rows, quantity one, no discounts. No database or remote service.
* grade.py generates complete UBL 2.1 and CII D16B XML. It uses the handler arrays for tax and monetary elements and wraps them with synthetic lines from plugin net and classification methods. It verifies the XSD with lxml and compiles both official EN 16931 stylesheets with SaxonC-HE. It checks every failed assertion ID, severity, count and node path, then separately checks the amounts, bases, rate order, prepaid amount, amount due and selected byte identities. Source VAT match covers VAT amounts only. Expected failures form part of the test.

## Editable controls

Change fixtures and the independent expected table in grade.py together when adding a case. The mixed basket uses the invented rows from issue #1788. The single basket uses new gross inputs of 12.09, 13.22, 14.13 and 12.76. All source amounts are strings. The experiments edit exact expressions in temporary copies. Original files stay intact.

| Case | Generation |
|---|---|
| whole, split, single | Unmodified handlers. Split supplies two shipping items externally. |
| whole_raw, reverse_raw, split_raw, single_raw | Round group total_tax once at all three sites. Reverse changes shipping key order only. |
| whole_rows, split_source, single_source | Also round each final tax row before accumulation, scoped to these settings. |
| partial | Change shared totals and CII to raw group sums. Keep stock UBL TaxTotal. |
| partial_rows, split_partial | Same incomplete rollout with per-row rounding. |
| inside, boundary | Move VAT between split subtotals in XML, holding total and gross fixed. |
| stale_detail | Keep stock single breakdown, change total VAT and gross together, remove rounding. |

For a negative check on the grader, substitute raw['split'] for rows['split'] in the split_source case in a disposable copy. Both rule sets still accept those amounts. The grader was verified to reject 402 / 127 against 401 / 128 cents. The directly supplied split and row rounding are diagnostic controls. Do not install the experimental substitutions as a production patch.
