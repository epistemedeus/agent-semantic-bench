#!/usr/bin/env python3
"""Generate synthetic receiving histories with OCP solids and stock primitives."""

from __future__ import annotations

import hashlib
import json
import os
import sys

from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_Sewing,
)
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakeSphere,
)
from OCP.gp import gp_Pnt
from OCP.IFSelect import IFSelect_RetDone
from OCP.Message import Message, Message_PrinterOStream
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS_Compound


HEADER_ONLY = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('synthetic'),'2;1');
FILE_NAME('noroot','2026-12-26T00:00:00',('none'),('none'),('none'),('none'),('none'));
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
ENDSEC;
END-ISO-10303-21;
"""


def _silence() -> None:
    Message.DefaultMessenger_s().RemovePrinters(
        Message_PrinterOStream.get_type_descriptor_s()
    )


def _write_shape(path: str, shape) -> None:
    writer = STEPControl_Writer()
    if writer.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone:
        raise RuntimeError(f"transfer failed for {path}")
    if writer.Write(path) != IFSelect_RetDone:
        raise RuntimeError(f"write failed for {path}")


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _compound(shapes) -> TopoDS_Compound:
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def _open_shell(solid):
    faces = []
    explorer = TopExp_Explorer(solid, TopAbs_FACE)
    while explorer.More():
        faces.append(explorer.Current())
        explorer.Next()
    sewing = BRepBuilderAPI_Sewing(1.0e-6)
    for face in faces[:5]:
        sewing.Add(face)
    sewing.Perform()
    return sewing.SewedShape()


def _file(line: str, part: str, path: str, digest: str) -> dict:
    return {"line": line, "part": part, "path": path, "bytes_sha256": digest}


def main(out_dir: str) -> None:
    _silence()
    os.makedirs(out_dir, exist_ok=True)

    box = BRepPrimAPI_MakeBox(10.0, 8.0, 6.0).Shape()
    small = BRepPrimAPI_MakeBox(3.0, 3.0, 3.0).Shape()
    cylinder = BRepPrimAPI_MakeCylinder(4.0, 12.0).Shape()
    sphere = BRepPrimAPI_MakeSphere(5.0).Shape()
    face = BRepBuilderAPI_MakeFace(
        BRepBuilderAPI_MakePolygon(
            gp_Pnt(0.0, 0.0, 0.0),
            gp_Pnt(8.0, 0.0, 0.0),
            gp_Pnt(8.0, 5.0, 0.0),
            gp_Pnt(0.0, 5.0, 0.0),
            True,
        ).Wire()
    ).Face()

    paths = {
        "bracket.stp": box,
        "block.stp": small,
        "pin.stp": cylinder,
        "ball.stp": sphere,
        "two_solids.stp": _compound([box, small]),
        "mixed.stp": _compound([box, face]),
        "repeat.stp": _compound([box, box]),
        "open_shell.stp": _open_shell(box),
    }
    written = {}
    for name, shape in paths.items():
        path = os.path.join(out_dir, name)
        _write_shape(path, shape)
        written[name] = _sha256(path)

    bad_path = os.path.join(out_dir, "bad.stp")
    with open(bad_path, "w", encoding="utf-8") as handle:
        handle.write("this is not a STEP file\n")
    written["bad.stp"] = _sha256(bad_path)

    noroot_path = os.path.join(out_dir, "noroot.stp")
    with open(noroot_path, "w", encoding="utf-8") as handle:
        handle.write(HEADER_ONLY)
    written["noroot.stp"] = _sha256(noroot_path)

    wrong_hash = "0" * 64
    missing_hash = "1" * 64

    queue = {
        "orders": [
            {
                "id": "PO100",
                "revision": "B",
                "lines": [{"line": "L1", "part": "BRACKET", "bodies": 1}],
            },
            {
                "id": "PO200",
                "revision": "A",
                "lines": [
                    {"line": "L1", "part": "PIN", "bodies": 1},
                    {"line": "L2", "part": "BLOCK", "bodies": 2},
                ],
            },
            {
                "id": "PO300",
                "revision": "C",
                "lines": [{"line": "L1", "part": "BALL", "bodies": 1}],
            },
        ],
        "events": [
            {
                "delivery": "D01",
                "order": "PO100",
                "revision": "A",
                "files": [_file("L1", "BRACKET", "bracket.stp", written["bracket.stp"])],
            },
            {
                "delivery": "D02",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "WRONG", "bracket.stp", written["bracket.stp"])],
            },
            {
                "delivery": "D03",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "missing.stp", missing_hash)],
            },
            {
                "delivery": "D04",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "bracket.stp", wrong_hash)],
            },
            {
                "delivery": "D05",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "bad.stp", written["bad.stp"])],
            },
            {
                "delivery": "D06",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "noroot.stp", written["noroot.stp"])],
            },
            {
                "delivery": "D07",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "mixed.stp", written["mixed.stp"])],
            },
            {
                "delivery": "D08",
                "order": "PO100",
                "revision": "B",
                "files": [
                    _file("L1", "BRACKET", "two_solids.stp", written["two_solids.stp"])
                ],
            },
            {
                "delivery": "D09",
                "order": "PO100",
                "revision": "B",
                "files": [
                    _file("L1", "BRACKET", "open_shell.stp", written["open_shell.stp"])
                ],
            },
            {
                "delivery": "D10",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "bracket.stp", written["bracket.stp"])],
            },
            {
                "delivery": "D11",
                "order": "PO100",
                "revision": "B",
                "files": [_file("L1", "BRACKET", "bracket.stp", written["bracket.stp"])],
            },
            {
                "delivery": "D12",
                "order": "PO200",
                "revision": "A",
                "files": [_file("L1", "PIN", "pin.stp", written["pin.stp"])],
            },
            {
                "delivery": "D13",
                "order": "PO200",
                "revision": "A",
                "files": [
                    _file("L1", "PIN", "pin.stp", written["pin.stp"]),
                    _file("L2", "BLOCK", "two_solids.stp", written["two_solids.stp"]),
                ],
            },
            {
                "delivery": "D14",
                "order": "PO300",
                "revision": "C",
                "files": [_file("L1", "BALL", "ball.stp", wrong_hash)],
            },
            {
                "delivery": "D14",
                "order": "PO300",
                "revision": "C",
                "files": [_file("L1", "BALL", "ball.stp", written["ball.stp"])],
            },
            {
                "delivery": "D15",
                "order": "PO300",
                "revision": "C",
                "files": [_file("L1", "BALL", "ball.stp", written["ball.stp"])],
            },
            {
                "delivery": "D16",
                "order": "PO200",
                "revision": "A",
                "files": [
                    _file("L1", "PIN", "ball.stp", written["ball.stp"]),
                    _file("L2", "BLOCK", "repeat.stp", written["repeat.stp"]),
                ],
            },
            {
                "delivery": "D17",
                "order": "PO100",
                "revision": "Z",
                "files": [_file("L9", "NOPE", "bracket.stp", written["bracket.stp"])],
            },
            {
                "delivery": "D18",
                "order": "PO100",
                "revision": "B",
                "files": [
                    _file("L1", "BRACKET", "bracket.stp", written["bracket.stp"]),
                    _file("L2", "EXTRA", "block.stp", written["block.stp"]),
                ],
            },
        ],
    }
    with open(os.path.join(out_dir, "queue.json"), "w", encoding="utf-8") as handle:
        json.dump(queue, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main(sys.argv[1])
