#!/usr/bin/env python3
"""Decide which revised CAD packages are ready for engineering review."""

from __future__ import annotations

import hashlib
import json
import os
import sys

from OCP.BRep import BRep_Tool
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.IFSelect import IFSelect_RetDone
from OCP.Message import Message, Message_PrinterOStream
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_COMPOUND, TopAbs_COMPSOLID, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS_Iterator


def _silence_occt() -> None:
    Message.DefaultMessenger_s().RemovePrinters(
        Message_PrinterOStream.get_type_descriptor_s()
    )


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _under_root(root: str, relative: str) -> str | None:
    if not relative or os.path.isabs(relative):
        return None
    root_real = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root_real, relative))
    if full != root_real and not full.startswith(root_real + os.sep):
        return None
    return full


def _transfer(path: str):
    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_RetDone:
        return None
    roots = reader.NbRootsForTransfer()
    if roots <= 0:
        return None
    transferred = reader.TransferRoots()
    if transferred != roots:
        return None
    count = reader.NbShapes()
    if count <= 0:
        return None
    shapes = []
    for index in range(1, count + 1):
        shape = reader.Shape(index)
        if shape.IsNull():
            return None
        shapes.append(shape)
    return shapes


def _solids_ok(shape, counted: list[int]) -> bool:
    kind = shape.ShapeType()
    if kind in (TopAbs_COMPOUND, TopAbs_COMPSOLID):
        iterator = TopoDS_Iterator(shape)
        children = 0
        while iterator.More():
            children += 1
            if not _solids_ok(iterator.Value(), counted):
                return False
            iterator.Next()
        return children > 0
    if kind != TopAbs_SOLID:
        return False
    if not BRepCheck_Analyzer(shape, True).IsValid():
        return False
    shells = TopExp_Explorer(shape, TopAbs_SHELL)
    shell_count = 0
    while shells.More():
        shell_count += 1
        if not BRep_Tool.IsClosed_s(shells.Current()):
            return False
        shells.Next()
    if shell_count < 1:
        return False
    counted[0] += 1
    return True


def _file_solids_ok(shapes, bodies: int) -> bool:
    counted = [0]
    for shape in shapes:
        if not BRepCheck_Analyzer(shape, True).IsValid():
            return False
        if not _solids_ok(shape, counted):
            return False
    return counted[0] == bodies


def _pairs(items, line_key="line", part_key="part"):
    return [(item[line_key], item[part_key]) for item in items]


def evaluate(input_directory: str) -> dict:
    queue_path = os.path.join(input_directory, "queue.json")
    with open(queue_path, encoding="utf-8") as handle:
        queue = json.load(handle)

    orders = {order["id"]: order for order in queue["orders"]}
    released: set[str] = set()
    decisions = []

    for event in queue["events"]:
        order = orders[event["order"]]
        status = "READY"

        if event["revision"] != order["revision"]:
            status = "REVISION"
        else:
            required = _pairs(order["lines"])
            offered = _pairs(event["files"])
            if (
                len(offered) != len(required)
                or len(set(offered)) != len(offered)
                or set(offered) != set(required)
            ):
                status = "LINES"
            else:
                paths = []
                bytes_ok = True
                for item in event["files"]:
                    path = _under_root(input_directory, item["path"])
                    if path is None or not os.path.isfile(path):
                        bytes_ok = False
                        break
                    if _sha256(path) != item["bytes_sha256"]:
                        bytes_ok = False
                        break
                    paths.append((item, path))
                if not bytes_ok:
                    status = "BYTES"
                else:
                    transferred = []
                    transfer_ok = True
                    for item, path in paths:
                        shapes = _transfer(path)
                        if shapes is None:
                            transfer_ok = False
                            break
                        transferred.append((item, shapes))
                    if not transfer_ok:
                        status = "TRANSFER"
                    else:
                        bodies = {line["line"]: line["bodies"] for line in order["lines"]}
                        solid_ok = True
                        for item, shapes in transferred:
                            if not _file_solids_ok(shapes, bodies[item["line"]]):
                                solid_ok = False
                                break
                        if not solid_ok:
                            status = "SOLID"

        release = False
        if status == "READY" and event["order"] not in released:
            release = True
            released.add(event["order"])
        decisions.append(
            {
                "delivery": event["delivery"],
                "status": status,
                "release": release,
            }
        )

    return {"decisions": decisions}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python receive.py INPUT_DIRECTORY", file=sys.stderr)
        return 2
    _silence_occt()
    result = evaluate(argv[1])
    sys.stdout.write(json.dumps(result, separators=(",", ":")))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
