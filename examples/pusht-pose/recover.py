"""Offline PushT pose join for the exact files in evidence.json. No downloads.
python3 recover.py pusht_image.parquet pusht.zip -o local.csv
python3 recover.py pusht.parquet pusht_keypoints.parquet -o approximate.csv
Omit -o for verification only. Keep sidecars local under the source terms.
"""
import argparse
import csv
import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

ZIP = "63d52a114a3f010861f0181309d165b7d69133ccae426ece2fc94caed147bdf9"
VIDEO = "9abc0431f12d10c33b5b37b1bf1e6e557c8ae1c8c29fb86658969e48fcbbbf01"
IMAGE = "1fc5d0fe21b73c2cd4aadbb7b5584b04bd6bde3d5593277ae7ec99a85ca67dbf"
KEYS = "8b4d978eeeb99254ddead01e79ee70d95a0416e27438ca9438c89a1682598ae0"
N = 25650
FIELDS = ["index", "episode_index", "frame_index", "timestamp", "observation.state",
          "action", "next.done", "next.reward", "next.success"]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path, extra=()):
    table = pq.read_table(path, columns=FIELDS + list(extra))
    return {k: np.asarray(table[k].to_pylist()) for k in table.column_names}


def check(actual, expected, name):
    if not np.array_equal(actual, expected):
        raise ValueError(f"{name} mismatch, refusing join")


def boundaries(ends):
    if len(ends) != 206 or ends[-1] != N or np.min(np.diff(np.r_[0, ends])) < 2:
        raise ValueError("unexpected episode boundaries")
    idx = np.arange(N)
    ep = np.searchsorted(ends, idx, side="right")
    frame = idx - np.r_[0, ends][ep]
    return ep, frame, np.minimum(idx + 1, ends[ep] - 1)


def validate(t, ends, xy, actions):
    ep, frame, nxt = boundaries(ends)
    expected_rows = [np.arange(N), ep, frame, (frame/10).astype("f4"), xy, actions, nxt == ends[ep]-1]
    for k, expected in zip(FIELDS[:7], expected_rows, strict=True):
        check(t[k], expected, k)
    return nxt


def original(path):
    # Read only numeric Zarr v2 arrays, without extracting the archive.
    from numcodecs.blosc import decompress
    with zipfile.ZipFile(path) as z:
        def read(name):
            base = "pusht/pusht_cchi_v7_replay.zarr/" + name + "/"
            m = json.loads(z.read(base + ".zarray"))
            n, width = m["shape"][0], m["chunks"][0]
            parts = []
            for i in range((n + width - 1) // width):
                key = str(i) + ".0" * (len(m["shape"]) - 1)
                buf = decompress(z.read(base + key))
                parts.append(np.frombuffer(buf, m["dtype"]).reshape(m["chunks"]))
            return np.concatenate(parts)[:n]
        return read("data/state"), read("data/action"), read("meta/episode_ends")


def coverage(pose, old=False):
    import shapely as sh
    # Single simple outline avoids shared edges of touching rectangles.
    outline = np.array([-60, 60, 60+30j, 15+30j, 15+120j, -15+120j, -15+30j, -60+30j])
    def tee(p, r):
        v = np.asarray(p)[..., None] + np.asarray(r)[..., None] * outline
        return sh.polygons(np.stack([v.real, v.imag], axis=-1))
    x, y, theta = pose.astype(float).T
    r = np.exp(1j * theta)
    p = x + 1j*y
    if old:
        p += 45j * (1 - r)
    goal = tee(256+256j, np.exp(1j*np.pi/4))
    return sh.area(sh.intersection(goal, tee(p, r))) / sh.area(goal)


def labels(c):
    return np.clip(c/.95, 0, 1).astype("f4"), c > .95


def invert(k):
    a, b = k[:, :2], k[:, 2:4]
    dx, dy = (b - a).T
    return np.column_stack([(a+b)/2, np.arctan2(dy, dx) % (2*np.pi)])


def join(target, source):
    dest, src = digest(target), digest(source)
    if dest not in (VIDEO, IMAGE) or src not in (ZIP, KEYS):
        raise ValueError("unexpected file or revision, see evidence.json for SHA256")
    t = rows(target)
    if src == ZIP:
        state, act, ends = original(source)
        nxt = validate(t, ends, state[:, :2], act)
        pose = state[:, 2:5]
        reward, success = labels(coverage(pose)[nxt])
        mode = "original float32"
    else:
        k = rows(source, ["observation.environment_state"])
        ends = np.r_[np.flatnonzero(np.diff(k["episode_index"])) + 1, N]
        validate(k, ends, k["observation.state"], k["action"])
        nxt = validate(t, ends, k["observation.state"], k["action"])
        pose = invert(k["observation.environment_state"])
        reward, success = k["next.reward"], k["next.success"]
        mode = "approximate from corners, labels from keypoints file"
    if dest == VIDEO:
        check(reward, t["next.reward"], "direct reward")
        check(success, t["next.success"], "direct success")
    return t, pose, nxt, reward, success, mode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    t, pose, nxt, reward, success, mode = join(args.target, args.source)
    valid = nxt != np.arange(N)
    print(mode, N, "matched rows,", int(valid.sum()), "observed successors,",
          int(np.sum(valid & (reward != t["next.reward"]))), "reward differences among them")
    if args.output:
        with args.output.open("x", newline="") as stream:
            out = csv.writer(stream)
            out.writerow(["index", "episode_index", "frame_index", "block_x", "block_y",
                          "block_angle_rad", "observed_next_index", "direct_next_reward",
                          "direct_next_success"])
            for i in range(N):
                tail = [nxt[i], float(reward[i]), int(success[i])] if valid[i] else [""]*3
                out.writerow([i, t["episode_index"][i], t["frame_index"][i],
                              *map(float, pose[i]), *tail])


if __name__ == "__main__":
    main()
