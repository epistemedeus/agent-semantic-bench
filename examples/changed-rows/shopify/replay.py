"""Offline Estuary Shopify dispute trace. From the pinned workspace root, see review.md."""
import asyncio, hashlib, json, logging, re, sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError
from estuary_cdk.capture import Task, common, request
from estuary_cdk.utils import json_merge_patch
from source_shopify_native import Connector, ConnectorState, EndpointConfig, api, resources as r
from source_shopify_native.graphql.client import ShopifyGraphQLClient, QueryError
from source_shopify_native.graphql.common import VERSION
from source_shopify_native.graphql.bulk_job_manager import BulkJobManager, BulkJobError
from source_shopify_native.models import (
    AccessToken, StoreCapabilities, StoreValidationContext, create_response_data_model,
)

if not __debug__:
    raise RuntimeError("Enable Python assertions")
PIN = "4c39b0864b3668e7fde62634833aa4ab25a8a43f"
LOCK = hashlib.sha256(Path("uv.lock").read_bytes()).hexdigest()
assert LOCK == "699213fd1fea463c31b3659e460e15d944a6c269c760e5388fb529023e81549e"
C = r.gql.SubscriptionContracts
assert VERSION == "2026-01" and C.SHOULD_USE_BULK_QUERIES and C in r.INCREMENTAL_RESOURCES
CAP = StoreCapabilities(frozenset(C.QUALIFYING_SCOPES[0]))
log = logging.getLogger("fixture")
logging.disable(logging.CRITICAL)  # expected failures are checked and reported below
A, B = "shop-a", "shop-b"
G = "gid://shopify/"
ID, OTHER = [G + "SubscriptionContract/" + i for i in ("41", "42")]
SHOP, ORDER = G + "Shop/11", G + "Order/71"
KEY = (A, ID)
T0, INDEX, T1, CANCEL, T2, T3 = ["2026-11-" + d + "T00:00:00Z"
                                 for d in ("01", "05", "11", "15", "21")] + ["2026-12-01T00:00:00Z"]
OLD = dict(id=ID, status="ACTIVE", updatedAt=INDEX, revisionId="90", originOrder={"id": ORDER})
NEW = dict(OLD, status="CANCELLED", updatedAt=CANCEL, revisionId="7")
PEER = dict(OLD, id=OTHER, originOrder={"id": G + "Order/72"})
TWIN = dict(OLD, originOrder={"id": G + "Order/73"}, revisionId="33")
POINT = f'{{ shop {{ id }} subscriptionContract(id: "{ID}") {{ id status updatedAt revisionId originOrder {{ id }} }} }}'
STATUS = '{ subscriptionContracts(first: 10, query: "status:CANCELLED") { edges { node { id status updatedAt revisionId originOrder { id } } } pageInfo { hasNextPage endCursor } } }'
report = dict(pin=PIN, uv_lock_sha256=LOCK, python=".".join(map(str, sys.version_info[:2])), connector_api=VERSION,
              synthetic=True, target=[A, SHOP, ORDER, ID], indexed_at=INDEX,
              capture={}, negative={}, diagnostic={}, consumer={}, illustration={})
jobs = []

def key(doc):
    return doc["_meta"]["store"], doc["id"]

def short(doc):
    return [*key(doc), doc.get("status"), doc.get("updatedAt"), doc.get("revisionId")]

def inc(state):
    return state["bindingStateV1"][C.NAME]["inc"]

class BulkHTTP:
    """Answer the connector's actual submit, poll and grouped JSONL download."""
    def __init__(self, shop, mode):
        self.shop, self.mode, self.trace = shop, mode, {}

    async def request(self, log, url, method, json):
        assert url == f"https://{self.shop}.myshopify.com/admin/api/{VERSION}/graphql.json"
        q = json["query"]
        if "bulkOperationRunQuery(" in q:
            assert not self.trace and "groupObjects: true" in q
            search, = re.findall(r'subscriptionContracts\(\s*query: "([^"]+)"', q)
            lo, hi = re.fullmatch(r"updated_at:>='([^']+)' AND updated_at:<='([^']+)'\s*", search).groups()
            assert lo < hi and all(field in q for field in ("revisionId", "updatedAt", "status", "originOrder"))
            # The index is a fixture input, independent of returned updatedAt.
            rows = [TWIN] if self.shop == B else [OLD if self.mode == "before" else NEW, PEER]
            self.rows = rows if lo <= INDEX <= hi else []
            if self.mode == "forced_late":
                self.rows = [OLD]  # explicit out-of-window fault, not a selection claim
            if self.mode == "id_only":
                self.rows = [{"id": ID}]  # clean EOF, incomplete content
            if self.mode == "again":
                self.rows = self.rows[::-1]
            jobs.append(len(jobs) + 1)
            self.trace.update(job=jobs[-1], search=search.strip(), selected=len(self.rows))
            self.job = dict(type="QUERY", id=G + f"BulkOperation/{jobs[-1]}", status="CREATED",
                            createdAt=T1 if self.mode == "before" else T3, completedAt=None, url=None, errorCode=None,
                            query=q.split('"""')[1])
            data = dict(bulkOperationRunQuery=dict(bulkOperation=self.job, userErrors=[]))
        else:
            assert f'node(id: "{self.job["id"]}")' in q
            fail = self.mode == "failed"
            self.job.update(status="FAILED" if fail else "COMPLETED",
                            errorCode="INTERNAL_SERVER_ERROR" if fail else None,
                            url="fixture" if self.rows and not fail else None)
            self.trace["poll"] = self.job["status"]
            data = dict(node=self.job)
        return encode(dict(data=data))

    async def request_lines(self, log, url, with_token):
        assert url == "fixture" and not with_token
        async def stream():
            self.trace["lines"] = 0
            for row in self.rows:
                self.trace["lines"] += 1
                yield encode(row)
            if self.mode == "cut":
                # Seeing parent 2 has already flushed parent 1 into Task's buffer.
                raise OSError("download interrupted")
        return None, stream

def encode(obj):
    return json.dumps(obj).encode()

class Sink:
    """Stand in for Flow. Keep only complete serialized transactions."""
    def __init__(self, state, stores):
        self.state, self.stores = deepcopy(state), stores
        self.docs, self.done, self.stop, self.patches = [], set(), Task.Stopping(), []

    async def commit(self, buf, **kw):
        buf.seek(0)
        *msgs, last = map(json.loads, buf)
        update = last["checkpoint"]["state"]
        assert update["mergePatch"]
        p = update["updated"]
        self.patches.append(p)
        json_merge_patch(self.state, deepcopy(p))
        binding = p["bindingStateV1"][C.NAME]
        if not binding or "last_initialized" in binding:
            assert not msgs
            return
        shop, = binding["inc"]
        assert shop in self.stores and shop not in self.done
        self.done.add(shop)
        for m in msgs:
            assert m["captured"]["binding"] == 0
            d = m["captured"]["doc"]
            assert key(d)[0] == shop and d["_meta"].get("op", "u") == "u"
            self.docs.append(d)
        if self.done == set(self.stores):
            self.stop.event.set()
        await self.stop.event.wait()  # one window per shop

    async def run(self, fn):
        async with asyncio.TaskGroup() as group:
            await fn(Task(log, Mock(), "repro", None, self.stop, group, self, "repro"))
        return self.stop.first_error

async def poll(label, previous, mode="current", start=T0, schedule=False, error=None, stores=(A,B)):
    state = deepcopy(previous)
    if schedule:
        # Simulate a missed run while stopped, without sleeping or touching the cursor.
        state["bindingStateV1"][C.NAME]["last_initialized"] = T2
    sink = Sink(state, stores)
    wires = {s: BulkHTTP(s, mode) for s in stores}
    async def context(log, http, cfg, *args):
        wire = wires[cfg.store]
        client = ShopifyGraphQLClient(wire, cfg.store)
        return r.StoreContext(wire, client, BulkJobManager(client, log), CAP, {C})

    config = EndpointConfig(stores=[dict(store=s, credentials=AccessToken(access_token="fixture"))
                                   for s in stores], start_date=start, advanced={"window_size": "P10D"})
    connector = Connector()
    with patch.object(r, "_create_store_context", context):
        discovery = await connector.discover(log, request.Discover(connectorType="IMAGE", config=config))
        d, = discovery.bindings
        assert d.key == ["/_meta/store", "/id"]
        if schedule:
            d.resourceConfig.schedule = "0 0 * * *"
        b = dict(stateKey=C.NAME, resourcePath=d.resourcePath, resourceConfig=d.resourceConfig,
                 collection=dict(name=C.NAME, key=d.key, writeSchema=d.documentSchema))
        cap = dict(name="repro", connectorType="IMAGE", config=config, intervalSeconds=1, bindings=[b])
        req = request.Open[EndpointConfig, common.ResourceConfigWithSchedule, ConnectorState](
            version="v", range={}, state=state, capture=cap)
        _, run = await connector.open(log, req)
        err = await sink.run(run)
    if error:
        assert type(err) is error and not sink.done and not sink.docs, err
    elif err:
        raise err
    if schedule:
        init = sink.patches[0]["bindingStateV1"][C.NAME]
        assert init["is_connector_initiated"] and all(v["cursor"] == start for v in init["inc"].values())
    trace = dict(scheduled=schedule, start=start, requests={s:w.trace for s,w in wires.items()},
                 committed_windows=sorted(sink.done), after=inc(sink.state),
                 captured=sorted(map(short, sink.docs), key=lambda row: row[0]))
    if err:
        trace["error"] = type(err).__name__
    if mode in ("forced_late", "id_only"):
        trace["forced_response"] = mode
    if schedule:
        trace["initial_checkpoint"] = init["inc"]
    report["negative" if err or mode == "id_only" else "capture"][label] = trace
    return sink, req.capture.bindings[0]

class Reply:
    def __init__(self, query, body):
        self.query, self.body, self.calls = query, body, 0

    async def request(self, log, url, method, json):
        assert method == "POST" and json == {"query": self.query}
        assert url == f"https://{A}.myshopify.com/admin/api/{VERSION}/graphql.json"
        self.calls += 1
        assert self.calls == 1
        return encode(self.body)

def point(row, shop=SHOP):
    return dict(data=dict(shop=dict(id=shop), subscriptionContract=row))

async def verify(body):
    # Read-only dispute check. The point response is never written to the binding.
    http = Reply(POINT, body)
    client = ShopifyGraphQLClient(http, A)
    try:
        data = await client.request(POINT, dict, log)
    except QueryError:
        return "GraphQL error"
    raw = data.get("subscriptionContract")
    if not isinstance(raw, dict) or any(not raw.get(k) for k in NEW):
        return "unresolved"
    if ((data.get("shop") or {}).get("id"), raw["id"], raw["originOrder"].get("id")) != (SHOP, ID, ORDER):
        return "identity mismatch"
    doc = C.model_validate(raw, context=StoreValidationContext(store=client.store))
    assert (doc.meta_.store, doc.id) == KEY
    return [doc.status, doc.updatedAt, doc.revisionId]

async def probe():
    answer = await verify(point(NEW))
    assert answer == ["CANCELLED", CANCEL, "7"]
    report["diagnostic"].update(query=POINT, read=answer)
    cases = {"null": point(None), "incomplete": point({"id": ID}),
             "wrong_shop": point(NEW, G+"Shop/12"), "wrong_contract": point(dict(NEW, id=OTHER)),
             "wrong_order": point(dict(NEW, originOrder=PEER["originOrder"])),
             "data_and_error": dict(point(NEW), errors=[dict(message="denied", extensions=dict(code="ACCESS_DENIED"))])}
    rejected = {k:await verify(v) for k,v in cases.items()}
    assert list(rejected.values()) == ["unresolved"]*2 + ["identity mismatch"]*3 + ["GraphQL error"]
    report["negative"]["point"] = rejected

    # Call the unbound helpers directly with synthetic query builders.
    async def paged(q, body, cursor):
        wire = Reply(q, body)
        items = [x async for x in api.fetch_incremental_unsorted(
            ShopifyGraphQLClient(wire,A), C, create_response_data_model(C), A, CAP,
            log, datetime.fromisoformat(cursor), build_query=lambda **kw: q)]
        assert wire.calls == 1
        return [x.isoformat() if isinstance(x, datetime) else [x.meta_.store,x.id,x.status] for x in items]
    try:
        await paged(POINT, point(NEW), T1)
        raise AssertionError("point unexpectedly passed connection validation")
    except ValidationError as err:
        missing = [list(e["loc"]) for e in err.errors() if e["type"] == "missing"]
        assert ["data","subscriptionContracts"] in missing
        report["negative"]["point_in_paged_helper_missing"] = missing
    async def line():
        yield encode(point(NEW))
    try:
        _ = [x async for x in C.process_result(log, line())]
        raise AssertionError("GraphQL envelope accepted as bulk JSONL")
    except RuntimeError as e:
        assert type(e) is RuntimeError
        report["negative"]["point_envelope_in_bulk_parser"] = type(e).__name__
    page = dict(data=dict(subscriptionContracts=dict(edges=[dict(node=NEW)], pageInfo=dict(hasNextPage=False))))
    early, late = await paged(STATUS, page, T1), await paged(STATUS, page, T2)
    assert early == [[A, ID, "CANCELLED"], datetime.fromisoformat(CANCEL).isoformat()] and late == []
    report["diagnostic"]["unbound_status_helper"] = dict(query=STATUS, by_cursor={T1:early,T2:late})
    # The sibling page fetcher consumes a connection without the incremental time test.
    id_query = STATUS.replace("status:CANCELLED", "id:41")
    async def page_fetch(q, body):
        wire = Reply(q, body)
        return [d async for d in api.backfill_incremental_unsorted(
            ShopifyGraphQLClient(wire,A), C, create_response_data_model(C), A, CAP,
            datetime.fromisoformat(T0), log, None, datetime.fromisoformat(T2),
            build_query=lambda *args, **kw: q)]
    for q, body, field in [(POINT,point(NEW),"subscriptionContracts"),
                           (id_query,dict(data=dict(subscriptionContracts=dict(
                               edges=[dict(node=NEW)],pageInfo=dict(hasNextPage=True)))),"pageInfo")]:
        try:
            await page_fetch(q, body)
            raise AssertionError("invalid page accepted")
        except ValidationError as e:
            loc = e.errors()[0]["loc"]
            assert loc[-1] == field
            report["negative"]["page_fetch_"+field] = loc
    doc, = await page_fetch(id_query, page)
    filtered = await paged(id_query, page, T2)
    assert filtered == []
    assert (doc.meta_.store, doc.id) == KEY and doc.status == "CANCELLED"
    extra = C.build_query_with_fragment(datetime.fromisoformat(T1), datetime.fromisoformat(T2),
                                        query="id:41", includeLegacyId=False)
    search, = re.findall(r'query: "([^"]+)"', extra)
    assert search == f"updated_at:>='{T1}' AND updated_at:<='{T2}' AND id:41"
    report["diagnostic"]["unbound_id_connection"] = dict(query=id_query, page_result=[A,doc.id,doc.status],
                                                          incremental_by_cursor={T2:filtered},
                                                          fragment_builder_search=search)
    return answer

async def replay(label, saved, corrected, binding):
    """Re-yield saved documents and their own end cursor. No HTTP or new cursor."""
    sink = Sink(corrected.state, [A])
    cur = common.ResourceState.Incremental.model_validate(inc(sink.state)[A])
    old_end = inc(saved.state)[A]["cursor"]
    seen = []
    async def saved_batch(log, cursor):
        for doc in saved.docs:
            if key(doc)[0] == A:
                seen.append(short(doc))
                yield C.model_validate(deepcopy(doc))
        yield datetime.fromisoformat(old_end)
    async def consume(t):
        empty = t.pending_digest()
        try:
            await common._binding_incremental_task(binding, 0, saved_batch, cur, t, A)
        finally:
            assert t.pending_digest() != empty  # real task buffered at least one capture
    count = len(jobs)
    try:
        await sink.run(consume)
        raise AssertionError("old cursor accepted")
    except ExceptionGroup as group:
        exc, = group.exceptions
        assert type(exc) is RuntimeError and "not greater than" in str(exc)
    assert seen and not sink.patches and not sink.docs and len(jobs) == count
    assert cur.cursor == datetime.fromisoformat(inc(corrected.state)[A]["cursor"])
    report["consumer"][label] = dict(input=seen, saved_end=old_end, current=inc(corrected.state)[A]["cursor"],
                                   new_jobs=0, buffered=True, commits=0, result="RuntimeError: cursor not greater")

async def main():
    first, binding = await poll("before", {}, "before")
    assert inc(first.state)[A]["cursor"] == T1
    baseline = {key(d):d for d in first.docs}
    assert set(baseline) == {KEY, (A,OTHER), (B,ID)} and baseline[KEY]["status"] == "ACTIVE"
    miss, _ = await poll("miss", first.state)
    assert not miss.docs and inc(miss.state)[A]["cursor"] == T2
    point_value = await probe()
    recent, _ = await poll("too_recent", miss.state, start=T1, schedule=True)
    assert not recent.docs and inc(recent.state)[A]["cursor"] == T2
    faults = {}
    for mode, err in [("failed", BulkJobError), ("cut", OSError)]:
        failed, _ = await poll(mode, miss.state, mode, schedule=True, error=err, stores=(A,))
        assert inc(failed.state)[A]["cursor"] == T0 and len(failed.patches) == 1
        faults[mode] = failed.state
    cut_state = faults["cut"]
    assert report["negative"]["cut"]["requests"][A]["lines"] == 2
    retry, _ = await poll("retry_cut", cut_state, stores=(A,))
    assert len(retry.patches) == 1 and inc(retry.state)[A]["cursor"] == T1
    partial, _ = await poll("id_only", cut_state, "id_only", stores=(A,))
    incomplete, = partial.docs
    assert key(incomplete) == KEY and "status" not in incomplete and inc(partial.state)[A]["cursor"] == T1
    fixed, _ = await poll("recovered", miss.state, schedule=True)
    rows = {key(d):d for d in fixed.docs}
    assert retry.docs == [d for d in fixed.docs if key(d)[0] == A]
    assert set(rows) == set(baseline) and inc(fixed.state)[A]["cursor"] == T1
    assert short(rows[KEY])[2:] == point_value
    assert [k for k in rows if rows[k] != baseline[k]] == [KEY]
    caught, _ = await poll("resume_after_recovery", fixed.state)
    assert not caught.docs and inc(caught.state)[A]["cursor"] == T2
    await replay("old_active", first, caught, binding)
    await replay("same_correction", fixed, fixed, binding)

    # Fork the same saved state into independent fresh reads, one with forced stale content.
    ordinary, _ = await poll("fresh_ordinary", caught.state, stores=(A,))
    assert not ordinary.docs and inc(ordinary.state)[A]["cursor"] == T3
    late, _ = await poll("forced_late", caught.state, "forced_late", stores=(A,))
    stale, = late.docs
    assert inc(late.state)[A]["cursor"] == T3 and stale == baseline[KEY]
    again, _ = await poll("fresh_repeat", caught.state, "again", schedule=True)
    assert {key(d):d for d in again.docs} == rows
    assert [key(d) for d in again.docs if key(d)[0] == A] == [(A, OTHER), KEY]
    assert inc(again.state)[A]["cursor"] == T1

    # Illustrative support ledger only. A conflict requires another scoped read.
    ledger = baseline.copy()
    def reconcile(batch, confirmed):
        changes = []
        for d in batch.docs:
            if key(d) != KEY or (d.get("originOrder") or {}).get("id") != ORDER:
                continue
            if short(d)[2:] == confirmed and ledger[KEY] != d:
                ledger[KEY] = d
                changes.append(KEY)
        return len(changes)
    assert reconcile(partial, point_value) == 0 and ledger == baseline
    changes = [reconcile(miss, point_value), reconcile(fixed, point_value)]
    check = await verify(point(NEW))
    changes += [reconcile(late, check), reconcile(again, check)]
    assert changes == [0,1,0,0] and ledger == rows
    report["illustration"] = dict(changes=dict(zip(["miss","recovery","conflict_after_recheck","repeat"],changes)),
                                   repeated_point=check, final=sorted(map(short,ledger.values())))
    print(json.dumps(report, indent=2, sort_keys=True))

asyncio.run(asyncio.wait_for(main(), 15))
