"""Standalone true-length example and extra controls. No server imports."""
from math import dist, isfinite, isclose
from pathlib import Path
from tempfile import mkdtemp
import ezdxf

def edge_length(msp, p, q, offset=10):
    if len(p) != 2 or len(q) != 2 or not all(map(isfinite, (*p,*q,offset))):
        raise ValueError("Expected finite 2D coordinates and offset")
    if dist(p,q) == 0:
        raise ValueError("Distinct endpoints required")
    dim = msp.add_aligned_dim(p1=p, p2=q, distance=offset)
    dim.render()
    return dim.dimension

if __name__ == "__main__":
    root = Path(mkdtemp(prefix="controls-")).resolve()
    print(root)
    for name,p,q,gap in [
        ("along",(0,0),(12,5),10), ("upright",(0,0),(0,13),10),
        ("fraction",(0,0),(13.2,0),10), ("returning",(21,8),(13,-7),-6),
        ("tutorial",(0,2),(3,0),1), ("sentinel",(0,0),(16,0),10)]:
        doc = ezdxf.new("R2010")
        doc.units = ezdxf.units.MM
        doc.layers.add("EDGE")
        m = doc.modelspace()
        m.add_line(p,q,dxfattribs={"layer":"EDGE"})
        e = edge_length(m,p,q,gap)
        if name == "sentinel":
            # Diagnostic only. Make the cached picture disagree with geometry.
            e.get_geometry_block().query("MTEXT")[0].text = "99"
        file = root/(name+".dxf")
        doc.saveas(file)
        saved = ezdxf.readfile(file).modelspace().query("DIMENSION")[0]
        assert isclose(abs(saved.get_measurement()),dist(p,q))
