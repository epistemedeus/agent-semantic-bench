"""Read only the ASCII R2010, single-segment planar fixtures in this example."""
import json, math, sys
from pathlib import Path

def inspect(path):
    lines = path.read_text(encoding="utf8").splitlines()
    assert len(lines)%2 == 0
    tags = [(int(k),v.strip()) for k,v in zip(lines[::2],lines[1::2])]
    def header(key):
        return tags[tags.index((9,"$"+key))+1][1]
    records = []
    for code,value in tags:
        if code == 0:
            records.append({0:value})
        else:
            records[-1][code] = value
    start = next(i for i,r in enumerate(records)
                 if r[0]=="SECTION" and r[2]=="ENTITIES")
    stop = next(i for i in range(start+1,len(records)) if records[i][0]=="ENDSEC")
    entities = records[start+1:stop]
    line, = (r for r in entities if r[0]=="LINE")
    dim, = (r for r in entities if r[0]=="DIMENSION")
    style, = (r for r in records if r[0]=="DIMSTYLE" and r[2]==dim[3])
    assert dim[3] == style[2] == "Standard"
    assert header("ACADVER") == "AC1024" and header("INSUNITS") == "4"
    assert int(dim[70]) == 32 and dim[1] == "<>" and float(style[144]) == 1
    assert line[8] == "EDGE" and dim[8] == "0"
    layer, = (r for r in records if r[0]=="LAYER" and r[2]==line[8])
    assert layer[6].upper()=="CONTINUOUS"
    active = False
    labels = []
    for r in records:
        if r[0]=="BLOCK":
            active = r[2]==dim[2]
        if r[0]=="ENDBLK":
            active = False
        if active and r[0]=="MTEXT":
            labels.append(r[1])
    label, = labels
    def xy(r,k):
        return float(r[k]),float(r[k+10])
    p,q = xy(line,10),xy(line,11)
    assert (p,q) == (xy(dim,13),xy(dim,14))
    angle = math.radians(float(dim[50]))
    dx,dy = q[0]-p[0],q[1]-p[1]
    proj = abs(dx*math.cos(angle)+dy*math.sin(angle))
    base = xy(dim,10)
    offset = (base[1]-p[1])*math.cos(angle)-(base[0]-p[0])*math.sin(angle)
    return dict(p=p,q=q,edge_mm=math.hypot(dx,dy),projection_mm=proj,
                type70=int(dim[70]),angle50=float(dim[50]),base=base,
                normal_offset_mm=offset,units=header("INSUNITS"),
                text1=dim[1],block2=dim[2],block_mtext=label,
                group42=dim.get(42),style45=style.get(45),style271=style.get(271),
                style278=style.get(278),header_DIMRND=header("DIMRND"))

if __name__ == "__main__":
    for file in sys.argv[1:]:
        print(Path(file).name, json.dumps(inspect(Path(file))))
