"""Run with python repro.py before.dxf or python repro.py after.dxf."""

import sys
from pathlib import Path

import ezdxf
from ezdxf import units

path = Path(sys.argv[1])
doc = ezdxf.new("R2010", units=units.MM)
doc.dimstyles.new(
    "MM",
    dxfattribs=dict(
        dimdec=2, dimlfac=1, dimzin=8, dimdsep=46, dimtxt=1, dimasz=0.8, dimgap=0.3
    ),
)
doc.dimstyles.get("MM").dxf.dimrnd = 0.0
msp = doc.modelspace()
msp.add_lwpolyline([(0, 0), (13.2, 0), (13.2, -2), (0, -2)], close=True)
dim = msp.add_linear_dim((0, 3), (0, 0), (13.2, 0), dimstyle="MM").dimension
dim.render()
doc.saveas(path)

doc = ezdxf.readfile(path)
dim = doc.modelspace().query("DIMENSION")[0]
block = dim.get_geometry_block()
label = block.query("MTEXT")[0].plain_text()
assert doc.dimstyles.get("MM").dxf.dimrnd == 0.0
assert dim.dxf.text == "<>" and dim.get_measurement() == 13.2
print(ezdxf.__version__, dim.get_measurement(), dim.dxf.text, block.name, label)
