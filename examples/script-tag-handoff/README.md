# A Shopify offer can disappear with an active app embed

A theme audit found one visible offer. The app said its replacement was active. In [this worked example](replay.csv), turning off the old loader left **zero** offers. Changing one container ID brought it back.

[An agency asked](https://community.shopify.dev/t/deprecation-script-tags-will-stop-running-on-march-1-2027/37108/21) how much of this check can be automated. [Shopify will stop injecting storefront ScriptTags on March 1, 2027](https://shopify.dev/changelog/posts/online-store-script-tags-deprecation). Start with three separate questions. Which app owns the tag? Is its replacement active on the published theme? Does the feature work in the right place with that replacement alone?

A storefront export can flag a script URL for follow-up. Shopify's [Admin query](https://shopify.dev/docs/api/admin-graphql/latest/queries/scriptTags) sees only tags created by the calling app. An empty result from a different app tells you nothing about that URL's owner. Shopify [normally removes an app's ScriptTags on uninstall](https://shopify.dev/docs/api/admin-rest/latest/resources/scripttag). Keep unexplained rows open.

For a storefront widget, ask the app team to match the **whole source URL**, including its query string, to a tag it owns. Have them identify the specific embed that replaces that feature and check it on the published theme. Then have theme QA test the placement with the old loader withheld in an isolated fixture. An active embed and a visible widget can coexist while the old loader still supplies the widget.

## One offer that looked ready

The same synthetic audit row appears in every run. The replacement targets `offer_slot1`. The old loader targets `offer_slot`. Both names and all data are invented.

| Evidence | Visible offers | Handoff |
| --- | ---: | --- |
| Another app returned zero tags | Unknown | Agency keeps ownership unresolved |
| Creator matched the URL on page two and confirmed the active embed | Unknown | Theme QA checks the feature |
| Both loaders, old slot | 1 | Withhold the old loader in the test |
| Embed alone, old slot | 0 | Correct the test template |
| Embed alone, new slot | 1 | Record this placement only |

The corrected fixture changes just the target container. This is a test case for a widget that requires a specific mount. Some apps position themselves automatically.

```diff
-<div id="offer_slot"></div>
+<div id="offer_slot1"></div>
```

### What to put in the audit ticket

> The app matched the full script URL on page two of its results. The embed was active on theme 701. In the isolated product template the offer appeared only with the old loader. After changing the container ID we saw one offer at the expected location. Check the other product templates before signing off.

## Run locally

Use Python 3.11 or later. Keep these files together in a private working directory. The scripts use the standard library. No store, login or package install is needed. Run the commands independently since the first three intentionally exit 1.

```sh
python3 -B handoff.py report.json other-app.json
python3 -B handoff.py report.json owners.json samples.json overlap
python3 -B handoff.py report.json owners.json samples.json broken
python3 -B handoff.py report.json owners.json samples.json fixed
python3 -B verify.py
```

Read [the result table](replay.csv) for all nine outcomes. With Google Chrome installed as `google-chrome`, run `python3 -B verify.py --browser` to compare a fresh local rendering of `replay.html` against `samples.json`. Only run the bundled synthetic fixture. The browser uses a disposable profile.

## Add a column set to an existing audit

1. Start with a saved [ScriptTag audit JSON v1.0.0](https://github.com/carthagesys/shopify-scripttag-audit/blob/5cc5779725abf19b3d48e104fc9bd81b0e772ec3/lib/scanner.mjs#L1106-L1135) or its field projection in `report.json`. Use the same capture throughout. Run `python3 -B handoff.py report.json` for the initial unresolved queue. Join the CSV to the audit by one-based row number in `thirdPartyScripts`, before sorting. Keep an untouched source copy.
2. The app team can run the check privately. `owners.json` is an array of local envelopes, one per app alias. Use one target domain, capture label (`scannedAt`) and confirmed published theme number throughout. For each app, `pages` holds saved GraphQL response data plus the input cursor `after`, starting at null. Include every page for the query. A query limited to the exact `src` works. `other-app.json` demonstrates a complete empty result. Never share raw responses or script URLs in tickets.
3. `extensions` holds the relevant records from that app's [App API](https://shopify.dev/docs/api/app-home/latest/apis/authentication-and-data/app-api). Match the outer extension handle and inner embed handle. Compare the nested theme GID to the report's numeric theme ID. `mapping` is the app team's explicit tag-to-feature assignment. One entry per tested tag names the expected feature, template and mount. Leave uncertain mappings out. The scanner's general embed flag cannot supply this link.
4. Record the settled state of a known eligible, isolated test case. `probe.js` counts matching nodes, visible boxes and placement inside the expected mount. The harness supplies the expected selector, eligibility and whether it withheld the old loader. In `samples.json` a named case holds one sample or an array for several rows. Each sample must match its app, capture, theme and mapping. Repeat separately for each required template. A new theme or build needs fresh evidence.
5. Read `source_row` and `owner_row` as one-based positions in those two input arrays. Blank owner means no unique match. Exit 1 means follow-up. Exit 2 means discard the run and check the inputs. Exit 0 only records one visible widget at the expected location in each sampled case. A zero-row report gets a row 0 coverage warning.

### Reading the result

The tool compares supplied records for one capture. A unique match is unique within that data. Keep the original report and sensitive values local. The output is a CSV of row numbers, observations and follow-up steps. Review analytics, multipurpose loaders and automatic placements separately.

A visible element still needs an interaction test. [Shopify's migration guide](https://shopify.dev/docs/apps/build/online-store/theme-app-extensions/migrate) explains merchant activation and the published-theme check. Repeat the check on theme changes.

## Adapt it to your next template

[Ask Neomorphic to map one widget](mailto:contact@neomorphic.io?subject=Shopify%20placement%20check). For $200, get one vendor mapping, a failing and corrected example, and a CSV check your team can repeat. Start with the widget and template name. Keep client exports private.
