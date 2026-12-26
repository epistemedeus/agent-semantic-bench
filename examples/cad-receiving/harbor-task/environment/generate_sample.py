#!/usr/bin/env python3
"""Write a small public sample queue. Not used for scoring."""

from __future__ import annotations

import hashlib
import json
import os
import sys

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.IFSelect import IFSelect_RetDone
from OCP.Message import Message, Message_PrinterOStream
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer


def _silence() -> None:
    Message.DefaultMessenger_s().RemovePrinters(
        Message_PrinterOStream.get_type_descriptor_s()
    )


def _write_shape(path: str, shape) -> None:
    writer = STEPControl_Writer()
    if writer.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone:
        raise RuntimeError("sample transfer failed")
    if writer.Write(path) != IFSelect_RetDone:
        raise RuntimeError("sample write failed")


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        digest.update(handle.read())
    return digest.hexdigest()


def main(out_dir: str) -> None:
    _silence()
    os.makedirs(out_dir, exist_ok=True)
    step_path = os.path.join(out_dir, "a.stp")
    _write_shape(step_path, BRepPrimAPI_MakeBox(10.0, 20.0, 30.0).Shape())
    queue = {
        "orders": [
            {
                "id": "PO9",
                "revision": "B",
                "lines": [{"line": "a", "part": "HX1", "bodies": 1}],
            }
        ],
        "events": [
            {
                "delivery": "D1",
                "order": "PO9",
                "revision": "B",
                "files": [
                    {
                        "line": "a",
                        "part": "HX1",
                        "path": "a.stp",
                        "bytes_sha256": _sha256(step_path),
                    }
                ],
            }
        ],
    }
    with open(os.path.join(out_dir, "queue.json"), "w", encoding="utf-8") as handle:
        json.dump(queue, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main(sys.argv[1])
