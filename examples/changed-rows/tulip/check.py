"""python3.12 -I -S -B check.py connector.py > trials.json"""
import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import patch

SHA = "0b8a756df62239224b0823ac2d97f8f10269a3a6c06540ad7e04559d92438127"
assert __debug__ and sys.version_info[:2] == (3, 12)
source = Path(sys.argv[1]).read_bytes()
assert hashlib.sha256(source).hexdigest() == SHA
code = compile(source, "connector.py", "exec")

def offline(event, args):
    if event.startswith("socket."):
        raise RuntimeError("offline only")

sys.addaudithook(offline)
seq, ts, stage = "_sequenceNumber", "_updatedAt", "stage__abcde_stage"

def at(s):
    return (datetime(2026, 1, 1, 12) + timedelta(seconds=s)).isoformat() + "Z"

def run(gap, fixed=False, hold=True, n=101):
    rows = {i:dict(id=str(i), _sequenceNumber=i, _createdAt=at(i-500),
                   _updatedAt=at(-10), abcde_stage="Ready") for i in range(1,n+1)}
    original = {i:r.copy() for i,r in rows.items()}
    sink = {}
    config = dict(table_id="lots", subdomain="offline", api_key="unused", api_secret="unused")
    def get(url, *, params, auth):
        if params is None:
            assert url == "https://offline.tulip.co/api/v3/tables/lots"
            body = dict(label="Lots", columns=[dict(name="abcde_stage",label="Stage",
                                                     dataType=dict(type="string"))])
        else:
            assert url == "https://offline.tulip.co/api/v3/tables/lots/records"
            assert len(pages) < 4
            if phase == "scan" and len(pages)==1:
                assert sink["1"][stage]=="Ready" and len(sink)==100
                if hold:
                    rows[1].update(abcde_stage="Hold", _updatedAt=at(0))
                rows[n].update(abcde_stage="Done", _updatedAt=at(gap))
            view = original if fixed and phase=="scan" else rows
            fields = json.loads(params["fields"])
            assert set(fields)==set(rows[1])
            assert json.loads(params["sortOptions"])==[dict(sortBy=seq,sortDir="asc")]
            assert (params["offset"],params["limit"])==(0,100)
            filters = json.loads(params["filters"])
            result = sorted(view.values(), key=lambda r:r[seq])
            for f in filters:
                assert f["functionType"]=="greaterThan" and f["field"] in (ts,seq)
                k = f["field"]
                convert = datetime.fromisoformat if k==ts else int
                result = [r for r in result if convert(r[k])>convert(f["arg"])]
            body = [{k:r[k] for k in fields} for r in result[:params["limit"]]]
            pages.append(dict(filters=filters,count=len(body),
                              endpoints=[body[0]["id"],body[-1]["id"]] if body else [],
                              witnesses=[r for r in body if r[seq] in (1,n)]))
        return Obj(status_code=200,json=lambda:body)
    def write(*,table,data):
        assert table=="lots__lots"
        sink[data["id"]]=data.copy()
        writes.append(data.copy())
    def save(*,state):
        checkpoints.append(state.copy())
    def fail(message):
        raise AssertionError(message)
    sdk = Obj(Connector=Obj, Logging=Obj(info=lambda m:None,warning=lambda m:None,error=fail),
              Operations=Obj(upsert=write,checkpoint=save))
    clock=iter(range(1000))
    ns={"__name__":"offline"}
    with patch.dict(sys.modules,{"requests":Obj(get=get),"fivetran_connector_sdk":sdk,
                                 "time":Obj(time=lambda:next(clock),sleep=fail)}):
        exec(code,ns)
    state=dict(cursor_mode="INCREMENTAL",last_sequence=0,last_updated_at=at(-10))
    out={}
    for phase in ("scan","next","retry"):
        writes,pages,checkpoints=[],[],[]
        ns["connector"].update(config.copy(),state.copy())
        assert len(checkpoints)==1 and checkpoints[0]["last_sequence"]==0
        assert set(sink)=={r["id"] for r in rows.values()}
        if phase=="scan":
            assert [p["count"] for p in pages]==[100,n-100]
            assert pages[1]["filters"]==pages[0]["filters"]+[dict(field=seq,functionType="greaterThan",arg=100)]
        else:
            assert pages[0]["filters"]==[dict(field=ts,functionType="greaterThan",
                                             arg=at((-10 if phase=="next" and (fixed or n==100) else gap)-60))]
        diff=[]
        for row in rows.values():
            expected=row.copy()
            expected[stage]=expected.pop("abcde_stage")
            if sink[row["id"]]!=expected:
                diff.append(row["id"])
        out[phase]=dict(input=state,pages=pages,checkpoint=checkpoints[0],ids_present=len(sink),
                        upserts=len(writes),writes_sha256=hashlib.sha256(json.dumps(writes,sort_keys=True).encode()).hexdigest(),
                        source1=rows[1].copy(),sink1=sink["1"],different_ids=diff)
        state=checkpoints[0]
        if phase!="scan":
            assert diff==(["1"] if hold and not fixed and n>100 and gap>=60 else [])
    assert rows[n]["abcde_stage"]=="Done"
    return out

results={str(g):run(g) for g in (59,60,61)}
results.update(fixed=run(61,fixed=True),no_hold=run(61,hold=False),both_behind=run(61,n=100))
for phase in results["61"]:
    for key in ("pages","checkpoint","writes_sha256"):
        assert results["61"][phase][key]==results["no_hold"][phase][key]
print(json.dumps(results,indent=2))
