# One label, two decisions

**Review jacket 02 in A. Review cap 01 in B.** The only change is which item received the conflicting inspection decision. Count the £24 refund F8 once in both cases.

Download [check.html](check.html) from GitHub and open the file in a browser with JavaScript enabled. Select **Case B** to move the inspection to the cap. Print either case for a handoff. The file works alone, accepts only preset choices and uses no network, storage or dependencies.

## Expected results

| Change | Cap 01 | Jacket 02 |
| --- | --- | --- |
| Reset to A | Matched · F8 issued | Review · compare G2 with approval before releasing D9 |
| Select Case B | Review · reconcile G2 with the approval and F8 | Track · D9 remains a draft |
| In Case B choose G2 blank | Review · outcome unknown | Track |
| Choose G3 correction | Matched | Track |
| Add delivery for D8 | Matched | Review · wrong draft |
| Switch to D9 linked to delivery | Matched | Matched · X5 and S5 confirm delivery |

Two copies of F8 still count once. A second reference F9 adds a finance check. A missing ledger entry leaves issuance unknown. A late G1 copy cannot clear G2.

## Where this helps

Use the pair to check whether a platform and an operator flag the same item. Direct review is simpler for one known discrepancy. For a handoff, one switch reuses the same facts without rebuilding two timelines. No time savings were measured.

One fictional order, two single units, one label. The references, sequence, corrections and review rules are invented. Matching ends at refund issuance and replacement delivery. Settlement, inventory, policy decisions and live actions are outside scope.

## Public context

- [ZigZag partner directory](https://www.zigzag.global/integration-partners) invites technology partners.
- [Mixed returns guide](https://my.zigzag.global/documentation/managing-returns-with-multiple-options) describes one label, partial approval, refunds and exchange drafts.
- [Separate RMS 2.17 notes](https://docs.zigzag.global/release-notes/rms/2.17) describe optional item updates on grading and changed outcomes on regrading. An unmapped grade sends no update. Silence alone cannot identify the cause.
- [ReturnPro, stages 2, 3 and 5](https://www.returnpro.com/resources/blog/reverse-logistics-process-step-by-step) separates receipt, inspection and reconciliation by returned unit.

These sources establish no shared API, connection, delivery guarantee or affiliation.

## Try this with your team

Give the same parcel summary to two reviewers. Can each one point to the item and inspection revision that conflict with the refund or exchange approval? If either person has to open a second system, note which record was missing from the first.
