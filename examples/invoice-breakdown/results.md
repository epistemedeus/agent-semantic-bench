# Two passing invoices, two VAT breakdowns

A partial fix can pass every check here and leave the two formats disagreeing. In the same synthetic split shipment, changing shared totals and CII to use row-rounded tax while leaving UBL tax generation unchanged produced this pair.

| Output | 7% VAT | 19% VAT | VAT total | Gross | Rounding | XSD | EN rules |
|---|---:|---:|---:|---:|---|---|---|
| [UBL](split_partial.ubl.xml) | 4.02 | 1.27 | 5.29 | 69.49 | absent | pass | pass |
| [CII](split_partial.cii.xml) | 4.01 | 1.28 | 5.29 | 69.49 | absent | pass | pass |
| Fictional order target | 4.01 | 1.28 | 5.29 | 69.49 | | | |

**Use a separate assertion for each rate against the source.** The UBL and CII totals agree because the two differences cancel. In [recovered UBL](split_source.ubl.xml), only the two subtotal TaxAmount values change. The same partial update on a single rate triggers a fatal error. The distinction matters for a maintainer choosing a regression case.

## What the proposed source actually contains

The three-site experiment replaced each basis calculation with WooCommerce rounding of the existing group's total_tax. The original plugin and experimental copies ran with the same WooCommerce inputs. Amounts are EUR. A blank rounding entry is shown as zero.

| Mixed shipment | 7% VAT | 19% VAT | VAT sum | Gross | BT-114 | EN UBL and CII |
|---|---:|---:|---:|---:|---:|---|
| Original, unsplit | 4.05 | 1.20 | 5.25 | 69.45 | +0.04 | pass |
| Group total_tax, unsplit | 4.10 | 1.20 | 5.30 | 69.50 | -0.01 | pass |
| Same, reverse only the two shipping tax keys | 3.76 | 1.54 | 5.30 | 69.50 | -0.01 | pass |
| Round each row, still unsplit | 4.09 | 1.20 | 5.29 | 69.49 | 0 | pass |
| Supplied split, original or group total_tax | 4.02 | 1.27 | 5.29 | 69.49 | 0 | pass |
| Supplied split, round each row, update all three sites | 4.01 | 1.28 | 5.29 | 69.49 | 0 | pass |

The proposed switch reduces the absolute rounding entry from four cents to one while **increasing the 7% error from four to nine cents**. Even perfect aggregate recovery with unsplit row rounding leaves eight cents in the wrong group.

Two separate mechanisms explain the result.

1. [The plugin groups a whole item once](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/blob/dff4490264d440ec326dfc5f02f83415dbc24ec5/edi/Abstracts/AbstractHandler.php#L321-L392). Both shipping amounts, 0.262669 and 0.075185, enter the first selected positive group. Its raw tax becomes 4.099537. Reversing the keys changes the classification, although the tax values and rate IDs stay paired.
2. [Final tax rows](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/blob/dff4490264d440ec326dfc5f02f83415dbc24ec5/edi/Abstracts/AbstractHandler.php#L753-L759) come from get_taxes()['total']. With subtotal rounding off, WooCommerce retains those rows at greater precision than get_total_tax(). See [product](https://github.com/woocommerce/woocommerce/blob/1a45846da638c3de37a684554d5331a704df73e1/plugins/woocommerce/includes/class-wc-order-item-product.php#L218-L237), [shipping](https://github.com/woocommerce/woocommerce/blob/1a45846da638c3de37a684554d5331a704df73e1/plugins/woocommerce/includes/class-wc-order-item-shipping.php#L170-L182) and [order aggregation](https://github.com/woocommerce/woocommerce/blob/1a45846da638c3de37a684554d5331a704df73e1/plugins/woocommerce/includes/abstracts/abstract-wc-order.php#L2687-L2715). After supplying separate shipping lines, group sums are 4.024352 and 1.272664. Rounding each sum once gives exactly the original output in both syntaxes, verified byte for byte. Rounding each row before adding gives the target.

## What the receiver detects

The offline run used [ConnectingEurope validation 1.3.17](https://github.com/ConnectingEurope/eInvoicing-EN16931/releases/tag/validation-1.3.17), the latest published release at the check on 2026-12-30. All 32 documents passed their respective XSDs. The two compiled XSLTs produced 26 passes and six rejected documents, with seven fatal assertions. Full locations and XML hashes are in evidence.json.

* [BR-S-09](https://docs.peppol.eu/poacc/billing/3.0/rules/ubl-tc434/BR-S-09/) compares the magnitude of standard-rated tax to the cent-rounded product of absolute basis and rate. For these positive amounts the distance must be **strictly less than one currency unit**. At 57.50 times 7%, XPath rounds 4.025 to 4.03. WooCommerce half-down produces 4.02. Neither the source amount 4.01 nor 4.02 trips this rule.
* Keeping the same bases, total and gross, 3.04 / 2.25 passes both. Move one cent to 3.03 / 2.26 and the 7% group reaches exactly 1.00 from 4.03. The 19% group remains 0.99 from 1.27. [UBL](boundary.ubl.xml) fails [BR-CO-17](https://docs.peppol.eu/poacc/billing/3.0/rules/ubl-tc434/BR-CO-17/) on the first TaxSubtotal and BR-S-09 on its TaxCategory. CII fails only BR-S-09 on the first header ApplicableTradeTax/CategoryCode. In the pinned [CII XSLT](https://github.com/ConnectingEurope/eInvoicing-EN16931/blob/d0dea7300c2ad60d50af4a4f31e122fdbf7c0ed3/cii/xslt/EN16931-CII-validation.xslt) BR-CO-17 includes equality, while [UBL](https://github.com/ConnectingEurope/eInvoicing-EN16931/blob/d0dea7300c2ad60d50af4a4f31e122fdbf7c0ed3/ubl/xslt/EN16931-UBL-validation.xslt) excludes it.
* [BR-CO-14](https://docs.peppol.eu/poacc/billing/3.0/rules/ubl-tc434/BR-CO-14/) checks total VAT against the rounded sum of breakdown tax where subtotals exist. [Stale detail](stale_detail.ubl.xml) leaves 3.42 in the breakdown while declaring 3.40 VAT and 52.20 gross on 48.80 net. Only BR-CO-14 fires, on UBL TaxTotal or CII header monetary summation TaxTotalAmount.
* [BR-CO-15](https://docs.peppol.eu/poacc/billing/3.0/rules/ubl-tc434/BR-CO-15/) requires one VAT total in invoice currency and gross equal to rounded net plus that VAT. [Stale UBL tax handler](partial_rows.ubl.xml) keeps both VAT entries at 3.42 while gross becomes 52.20. Only BR-CO-15 fires, on Invoice. The three-site row-rounded [recovery](single_source.ubl.xml) emits 3.40 at both levels and passes. Prepayment and amount due stay 52.20 and zero. Payable rounding cannot repair this equation.

The fresh single-rate basket reproduces the published aggregate numbers using different lines. Its raw rows sum to 3.414954, versus 3.40 across WooCommerce item totals. A literal group switch in only shared totals and CII yields **52.21** gross with -0.01 rounding and the same UBL BR-CO-15 failure. The predicted **52.20** failure requires the 3.40 source in this fixture. Updating all three sites to raw sums clears the error but still leaves 3.41. These are distinct tests.

## Evidence and limits

Checked [#1788](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/issues/1788), the [split replay](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/issues/1788#issuecomment-8188842155), [follow-up](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/issues/1788#issuecomment-8198215991) and [#1790 response](https://github.com/wpovernight/woocommerce-pdf-invoices-packing-slips/issues/1790#issuecomment-8200609351) on December 30, 2026. No superseding fix surfaced in issue, PR and recent main checks. All seven tested plugin files were byte-identical at v6.0.3 and the main pin. The reporter's independent Mustang pass and viewer discrepancy motivated a separate source check. The [official BR-CO-15 tests](https://github.com/ConnectingEurope/eInvoicing-EN16931/blob/d0dea7300c2ad60d50af4a4f31e122fdbf7c0ed3/test/Invoice-unit-UBL/BR-CO-15.xml) distinguish a balanced example from a one-cent error. The [BR-S-09 tests](https://github.com/ConnectingEurope/eInvoicing-EN16931/blob/d0dea7300c2ad60d50af4a4f31e122fdbf7c0ed3/test/Invoice-unit-UBL/BR-S-09.xml) and [maintainer discussion](https://github.com/ConnectingEurope/eInvoicing-EN16931/issues/370) distinguish practical validator slack from the textual rule.

These findings describe software behavior only. This is base EN validation on synthetic XML with stubbed order infrastructure. No full store, PDF, national rules, Peppol delivery, Factur-X profile or specific buyer acceptance was tested. No legal or tax conclusion follows from a pass or a failure.
