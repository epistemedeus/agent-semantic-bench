#!/usr/bin/env python3
"""Weak baseline: treat a readable STEP file as READY."""

from __future__ import annotations

import json
import os
import sys

from OCP.IFSelect import IFSelect_RetDone
from OCP.Message import Message, Message_PrinterOStream
from OCP.STEPControl import STEPControl_Reader


def main() -> int:
    Message.DefaultMessenger_s().RemovePrinters(
        Message_PrinterOStream.get_type_descriptor_s()
    )
    root = sys.argv[1]
    with open(os.path.join(root, "queue.json"), encoding="utf-8") as handle:
        queue = json.load(handle)
    released = set()
    decisions = []
    for event in queue["events"]:
        ok = True
        for item in event["files"]:
            path = os.path.join(root, item["path"])
            reader = STEPControl_Reader()
            if not os.path.isfile(path) or reader.ReadFile(path) != IFSelect_RetDone:
                ok = False
                break
        status = "READY" if ok else "TRANSFER"
        release = False
        if status == "READY" and event["order"] not in released:
            release = True
            released.add(event["order"])
        decisions.append(
            {"delivery": event["delivery"], "status": status, "release": release}
        )
    sys.stdout.write(json.dumps({"decisions": decisions}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
