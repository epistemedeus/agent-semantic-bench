# CAD receiving desk

Write receive.py for our engineering review queue. We have Python 3.12, its standard library and cadquery-ocp-novtk==7.9.3.1.1. Run locally as python receive.py INPUT_DIRECTORY. Read queue.json there and the STEP files it names, without changing them. No network. Our next tool expects only one JSON document on stdout, and exit 0 on a completed run, including holds.

Example input (one order, one delivery)

    {"orders":[{"id":"PO9","revision":"B","lines":[{"line":"a","part":"HX1","bodies":1}]}],
     "events":[{"delivery":"D1","order":"PO9","revision":"B","files":[{"line":"a","part":"HX1","path":"a.stp","bytes_sha256":"<64 lowercase hex digits>"}]}]}

Example output if this is accepted

    {"decisions":[{"delivery":"D1","status":"READY","release":true}]}

Send one result per event in time order, exactly as received. Each event is a complete snapshot, even when the supplier reuses a delivery ID. Release each order to CAD review on its first READY event only. Keep checking everything that follows. Leave release false everywhere else.

Use the first applicable reason for the package as a whole.

| Status | Reason |
| --- | --- |
| REVISION | Wrong target revision. |
| LINES | Any missing, extra or duplicate line and part pairing. |
| BYTES | Missing file or SHA-256 mismatch. |
| TRANSFER | The STEP reader cannot read or fully transfer a file, including zero roots, zero shapes or null shapes. |
| SOLID | A transferred file contains anything except valid closed solid bodies, or the number of bodies in it differs from that line’s order. Count every placement. |
| READY | All checks passed. |

Order IDs are unique, orders stay fixed and all delivery events refer to known orders. Line IDs are unique within an order. A delivery ID belongs to one order. IDs and part codes are case sensitive, quantities positive, paths relative to INPUT_DIRECTORY. Files can appear in any order.
