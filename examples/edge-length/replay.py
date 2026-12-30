"""python replay.py /absolute/path/to/server.py   (see README.md)"""
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path

def replay(server, root):
    assert hashlib.sha256(server.read_bytes()).hexdigest() == (
        "af99e78bff91ebd6e983e4372ddd4905eb4cbb2eba4e5d2cb5183fefc7b8f34d")
    with (root/"stdio.jsonl").open("x") as log, subprocess.Popen(
            [sys.executable, "-B", str(server)], cwd=root,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def rpc(method, params, notify=False):
            msg = dict(jsonrpc="2.0", method=method, params=params)
            if not notify:
                rpc.seq += 1
                msg["id"] = rpc.seq
            line = json.dumps(msg) + "\n"
            log.write(line)
            proc.stdin.write(line)
            proc.stdin.flush()
            if not notify:
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        raise EOFError(method)
                    log.write(line)
                    reply = json.loads(line)
                    if reply.get("id") == rpc.seq:
                        assert not reply["result"].get("isError"), reply
                        return reply["result"]
        rpc.seq = 0
        rpc("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                              clientInfo=dict(name="length-check", version="1")))
        rpc("notifications/initialized", {}, True)
        rpc("tools/list", {})
        def call(name, **args):
            return rpc("tools/call", dict(name=name, arguments=args))
        for name,x,y in [("horizontal",100,0), ("vertical",0,13),
                         ("slope",12,5), ("decimal",13.2,0)]:
            path = root/(name+".dxf")
            assert not path.exists()
            call("new_drawing", path=str(path))
            points = dict(x1=0, y1=0, x2=x, y2=y)
            call("draw_line", layer="EDGE", **points)
            call("add_dimension", **points)
            call("save_drawing", path=str(path))
            assert path.is_file()
        proc.stdin.close()
        assert proc.wait(timeout=15) == 0

if __name__ == "__main__":
    target = Path(tempfile.mkdtemp(prefix="length-")).resolve()
    print(target, flush=True)
    replay(Path(sys.argv[1]).resolve(strict=True), target)

