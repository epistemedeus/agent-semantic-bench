# Receiving a replacement part

A fabrication group receives revised models from several suppliers. Decide which package revisions are ready for the CAD team's next review. Your output controls a review queue. The files in this exercise use invented records and simple solids. A successful review handoff does not authorize production.

Write `receive.py` for Python 3.12, using the installed `cadquery-ocp-novtk==7.9.3.1.1` and the standard library. The command `python receive.py INPUT_DIRECTORY` reads `queue.json` and local files there, writes only one JSON object to stdout and exits 0 for a completed evaluation, including held packages. Do not modify the input files. Do not call external services. Relative paths stay under INPUT_DIRECTORY. All inputs conform to the following schema. All counts are positive integers. Identities are exact case-sensitive strings. No other files are authoritative.

```json
{"orders":[{"id":"PO9","revision":"B","lines":[{"line":"a","part":"HX1","bodies":1}]}],
 "events":[{"delivery":"D1","order":"PO9","revision":"B","files":[{"line":"a","part":"HX1","path":"a.stp","bytes_sha256":"<64 lowercase hex digits>"}]}]}
```

Orders have distinct IDs and fixed target revisions for the entire run. Line IDs are unique within each order. The events are chronological, reference known orders and are separate complete snapshots. A delivery ID belongs to a single order. A later snapshot may replace a held package, including under the same delivery ID. Evaluate each event at its own point in time, without combining files across events. Emit exactly one row per event in input order. For example, if the file is accepted, emit

```json
{"decisions":[{"delivery":"D1","status":"READY","release":true}]}
```

Choose the first applicable status for each event, in this order.

1. `REVISION` if the event revision differs from the order revision.
2. `LINES` unless every required (line, part) pair appears exactly once with no other pairs. The file path and file content do not define line identity.
3. `BYTES` if any named file is missing or its SHA-256 differs from the manifest.
4. `TRANSFER` if any file cannot be read by OCCT's STEPControl_Reader, has zero candidate roots, does not transfer every candidate root, or returns zero shapes or a null shape. Use ReadFile and TransferRoots on a fresh reader per input file.
5. `SOLID` if any file fails any check below. Apply these checks to each line separately.
6. `READY` otherwise.

For SOLID, inspect all returned shapes. Require BRepCheck_Analyzer with geometric checks to accept every returned shape and each solid. Descend through compounds and compsolids, counting occurrences, including repeated instances. Each branch must end in a solid. Empty containers, faces, shells, wires and other loose geometry outside a solid fail. Each solid must contain at least one shell and every shell must be closed under BRep_Tool.IsClosed_s. The number of solid occurrences in that file must match the line's bodies value. Treat a whole solid as one body. Its internal faces and shells are part of that body.

Set `release` to true only for the first READY event of an order. Keep evaluating every later event and report its actual status, but never release the same order twice. Holds do not consume that first release. Only the three shown output fields are required per row.
