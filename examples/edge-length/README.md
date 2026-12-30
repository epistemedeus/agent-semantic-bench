# Width or edge length?

A 13 mm edge can have a width of 12 mm or even zero. When an agent draws a dimension, ask which of those quantities a machinist needs.

These four R2010 drawings use millimetres. Each pair has the same endpoints. Open the drawings in LibreCAD or [see the paired prints](prints.png), rows two and three.

| Endpoint from (0, 0) | Horizontal dimension | Aligned dimension |
| --- | --- | --- |
| (0, 13) | [0 mm](vertical.dxf) | [13 mm](upright.dxf) |
| (12, 5) | [12 mm](slope.dxf) | [13 mm](along.dxf) |

The left column of dimensions comes from [add_dimension](https://github.com/Yassin8668/librecad-mcp/blob/f0de7004f012fb1caa9cffc01bc2def6198e3779/server.py) called over MCP stdio. With ezdxf 1.4.5 the default dimension axis is horizontal. A vertical edge projects to one point on that axis. For width, keep the projection. For height use a vertical axis. For length, the right column uses a separate [aligned example](length.py) on the same endpoints.

```python
msp.add_aligned_dim(p1=(0, 0), p2=(12, 5), distance=10).render()
```

LibreCAD 2.2.0.2 printed the numbers in the table above. All four files use automatic dimension text. The sloped edge uses an axis of 0° on the left and about 22.62° on the right. Both store DXF group 70 as 32. To check the measurement independently, read the endpoints and project them onto the axis in group 50. This [small reader](check.py) expects the single-line examples here.

```sh
python3 check.py vertical.dxf upright.dxf slope.dxf along.dxf
```

## Try the original path

Work in an isolated scratch directory with Python 3.12, assertions enabled, and the reviewed [upstream file](https://github.com/Yassin8668/librecad-mcp/blob/f0de7004f012fb1caa9cffc01bc2def6198e3779/server.py). This example leaves that file in its own directory. The reader checks its digest before launching it. On Linux with GitHub CLI and LibreCAD installed, run the following beside these scripts.

```sh
set -eu
work=$(mktemp -d)
python3 -m venv "$work/venv"
py="$work/venv/bin/python"
"$py" -m pip install mcp==2.4.1 ezdxf==1.4.5
rev=f0de7004f012fb1caa9cffc01bc2def6198e3779
gh api "repos/Yassin8668/librecad-mcp/contents/server.py?ref=$rev" --jq .content | base64 -d > "$work/server.py"
a=$("$py" replay.py "$work/server.py")
b=$("$py" length.py)
"$py" check.py "$a"/*.dxf "$b"/*.dxf
mkdir "$work/home"
HOME="$work/home" QT_QPA_PLATFORM=offscreen librecad dxf2pdf -a -m -f 10,10,10,10 "$a"/*.dxf "$b"/*.dxf
```

## Why read the printed result?

The first row of the [sheet](prints.png) shows the 100 and 13.2 mm horizontal controls. The decimal separator in these files is a comma. The bottom rows include extra print controls. In the 16 mm sentinel, the cached picture text was deliberately set to 99. LibreCAD still printed 16. Its unchanged twin also printed 16. Re-rendering the 13.2 mm dimension with ezdxf after saving and reopening could change the cached text to 13, yet this LibreCAD export still printed 13.2. See the [separate rounding example](../dimension-label/README.md).

Use the actual receiving application to check the output. These measurements cover the specified export version. A drawing with a different style, projection, scale or tolerance needs its own check.
