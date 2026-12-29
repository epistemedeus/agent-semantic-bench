"""Reproduce the controlled PushT window swap. Offline unless --fetch is set."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

pa.set_cpu_count(1)
pa.set_io_thread_count(1)
REV = "7628202a2180972f291ba1bc6723834921e72c19"
BASE = "https://huggingface.co/datasets/lerobot/pusht/resolve/" + REV + "/"
CAM = "videos/observation.image/"
START, STOP = CAM + "from_timestamp", CAM + "to_timestamp"
INFO = "meta/info.json"
META = "meta/episodes/chunk-000/file-000.parquet"
DATA = "data/chunk-000/file-000.parquet"
VIDEO = CAM + "chunk-000/file-000.mp4"
PINS = {
    INFO: (2261, "0b46becc21ad92b117da1e95daf44110bb21d0bde75638b4ad167c8ccd959d38"),
    META: (106584, "bc1226f33d3d1635ec1954f9942073709be8e106fde5f4f16b9d52edc4e0ebc4"),
    DATA: (674393, "9abc0431f12d10c33b5b37b1bf1e6e557c8ae1c8c29fb86658969e48fcbbbf01"),
    VIDEO: (6890970, "f58d11857651dad5983c021b56a50a68a6ce19068834c1fb5cac099219fb3a78"),
}
FPS, TOL = 10, 0.0001
METHODS = ("timestamp_count", "source_order", "rgb_reference", "blue_5px")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def verify(path, name):
    size, sha = PINS[name]
    require(path.is_file() and path.stat().st_size == size, "wrong size: " + name)
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == sha, "wrong hash: " + name)


def prepare(root, fetch):
    for name, (size, _) in PINS.items():
        path = root / name
        if not path.exists():
            require(fetch, "missing " + name + ", use --fetch to download")
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent) as out:
                status = subprocess.run([
                    "curl", "-q", "-fsL", "--proto", "=https", "--proto-redir", "=https",
                    "--max-time", "120", "--max-filesize", str(size), BASE + name
                ], stdout=out).returncode
                require(status == 0, f"download failed ({status}): {name}")
                verify(Path(out.name), name)
                os.link(out.name, path)
        verify(path, name)


def load(root):
    info = json.loads((root / INFO).read_bytes())
    require(info["codebase_version"] == "v3.0" and info["fps"] == FPS, "schema")
    fields = ["episode_index", "length", "dataset_from_index", "dataset_to_index",
              START, STOP] + [p + k for p in ("data/", CAM) for k in ("chunk_index", "file_index")]
    meta = pq.ParquetFile(root / META).read(columns=fields, use_threads=False).to_pylist()
    keys = ["index", "episode_index", "frame_index", "timestamp", "observation.state", "action"]
    table = pq.ParquetFile(root / DATA).read(columns=keys, use_threads=False)
    data = {k: np.asarray(table[k].to_pylist()) for k in keys}
    n = len(table)
    require(n == info["total_frames"] == 25650 and len(meta) == info["total_episodes"] == 206,
            "totals")
    require(np.array_equal(data["index"], np.arange(n)), "global index")
    for key in keys[-2:]:
        require(data[key].shape == (n, 2) and np.isfinite(data[key]).all(), key)
    pos = 0
    for e, row in enumerate(meta):
        a, b = row["dataset_from_index"], row["dataset_to_index"]
        require(row["episode_index"] == e and a == pos and b - a == row["length"] > 0,
                f"episode span {e}")
        require(all(row[k] == 0 for k in fields[6:]), "unexpected shard")
        require(np.all(data["episode_index"][a:b] == e) and
                np.array_equal(data["frame_index"][a:b], np.arange(b-a)), "episode keys")
        pos = b
    require(pos == n, "coverage")
    return meta, data


def select(meta):
    groups = defaultdict(list)
    for e, row in enumerate(meta):
        if e not in (1, 43):
            groups[row["length"]].append(e)
    pairs, skipped = [], []
    for length, ids in sorted(groups.items()):
        pairs.extend(zip(ids[::2], ids[1::2]))
        if len(ids) % 2:
            skipped.append(ids[-1])
    return pairs, skipped


def transpose(meta, pairs):
    changed = [row.copy() for row in meta]
    for a, b in pairs:
        require(meta[a]["length"] == meta[b]["length"], "different lengths")
        for key in (START, STOP):
            changed[a][key], changed[b][key] = meta[b][key], meta[a][key]
    return changed


def decode(path, n):
    count = 0
    with av.open(str(path)) as container:
        container.streams.video[0].thread_count = 1
        for frame in container.decode(video=0):
            require(count < n and frame.pts * frame.time_base * FPS == count, "video grid")
            rgb = frame.to_ndarray(format="rgb24")
            require(rgb.shape == (96, 96, 3), "camera shape")
            yield count, float(frame.pts * frame.time_base), rgb
            count += 1
    require(count == n, "decoded frame count")


def read_windows(path, meta, data):
    # Visit the declared windows in physical order. Emit target rows by key.
    n = len(data["index"])
    frames = decode(path, n)
    for row in sorted(meta, key=lambda r: r[START]):
        start, stop = row[START], row[STOP]
        lo, hi = round(start * FPS), round(stop * FPS)
        require(abs(lo/FPS - start) <= TOL and abs(hi/FPS - stop) <= TOL, "off-grid span")
        a, b = row["dataset_from_index"], row["dataset_to_index"]
        require(hi - lo == b - a, "window count")
        for j in range(b-a):
            source, pts, rgb = next(frames)
            require(source == lo + j, "gap or overlap")
            i = a + j
            yield (i, source, pts - start, rgb, data["observation.state"][i], data["action"][i])
    require(next(frames, None) is None, "unused frames")


def center(rgb):
    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    y, x = np.where((b-r > 90) & (b-g > 65))
    if len(x) < 3:
        return None
    return float(x.mean()) + 0.5, float(y.mean()) + 0.5


def measure(path, meta, data, reference, ids):
    n = len(reference)
    flags = np.zeros((n, len(METHODS)), dtype=bool)
    distances = np.full(n, np.nan)
    sources = np.full(n, -1)
    actions = np.empty((n, 2), dtype="<f4")
    clock_max = 0.0
    for i, source, local, rgb, state, action in read_windows(path, meta, data):
        sources[i], actions[i] = source, action
        t = data["timestamp"][i]
        require(math.isfinite(t), "invalid timestamp")
        error = max(abs(t - local), abs(t - data["frame_index"][i]/FPS))
        clock_max = max(clock_max, error)
        xy = center(rgb)
        if xy is not None:
            distances[i] = math.dist(xy, state * (96/512))
        flags[i] = (error > TOL, source != data["index"][i],
                    hashlib.sha256(rgb).digest() != reference[i], distances[i] > 5)
    require(np.all(sources >= 0) and np.array_equal(actions, data["action"]), "row binding")
    batches = []
    for e in ids:
        row = meta[e]
        batches.append(np.arange(row["dataset_from_index"], row["dataset_to_index"]))
    ix = np.concatenate(batches)
    scores = {}
    for k, method in enumerate(METHODS):
        scores[method] = dict(frames=int(flags[ix, k].sum()),
                              episodes=sum(bool(flags[s, k].any()) for s in batches))
    lengths = [int(flags[s, -1].sum()) for s in batches]
    observed = distances[ix]
    finite = observed[np.isfinite(observed)]
    summary = dict(flagged=scores, unscorable_frames=len(ix)-len(finite),
                   max_clock_error_seconds=round(clock_max, 12),
                   action_f32le_sha256=hashlib.sha256(actions[ix].tobytes()).hexdigest(),
                   distance_px_min_median_max=[round(float(v), 7) for v in
                                               (finite.min(), np.median(finite), finite.max())]
                   if len(finite) else None)
    return summary, lengths, sources, distances, ix


def evaluate(root):
    meta, data = load(root)
    pairs, skipped = select(meta)
    ids = sorted(e for pair in pairs for e in pair)
    require(ids and len(ids) == len(set(ids)) and not set(ids) & {1, 43}, "selection")
    path = root / VIDEO
    ref = [hashlib.sha256(rgb).digest() for _, _, rgb in decode(path, len(data["index"]))]
    swapped = transpose(meta, pairs)
    restored = transpose(swapped, pairs)
    require(meta == restored, "inverse failed")
    results, counts = {}, []
    for name, mapping in (("original", meta), ("swapped", swapped), ("restored", restored)):
        summary, hits, sources, distances, ix = measure(path, mapping, data, ref, ids)
        results[name] = summary
        counts.append(hits)
        if name == "swapped":
            partner = {x: y for a, b in pairs for x, y in ((a, b), (b, a))}
            expected = np.concatenate([np.arange(meta[partner[e]]["dataset_from_index"],
                                                 meta[partner[e]]["dataset_to_index"]) for e in ids])
            require(np.array_equal(sources[ix], expected), "wrong transposition")
            misses = {e: meta[e]["length"]-h for e, h in zip(ids, hits)}
            worst = max(ids, key=misses.get)
            close = ix[distances[ix] <= 5]
            example = None
            if len(close):
                i = int(close[np.argmin(distances[close])])
                s = int(sources[i])
                example = dict(target=int(data["episode_index"][i]), donor=int(data["episode_index"][s]),
                               local_frame=int(data["frame_index"][i]), target_row=i, source_frame=s,
                               distance_px=round(float(distances[i]), 7),
                               identical_rgb=ref[i] == ref[s],
                               target_state=data["observation.state"][i].tolist(),
                               target_action=data["action"][i].tolist())
            failure = dict(closest_missed_frame=example, most_missed_target=worst,
                           donor=partner[worst], missed=misses[worst], length=meta[worst]["length"],
                           total_missed=sum(misses.values()),
                           wholly_missed=[e for e in ids if misses[e] == meta[e]["length"]],
                           partially_missed=sum(0 < misses[e] < meta[e]["length"] for e in ids))
        else:
            require(np.array_equal(sources, data["index"]), "control binding")
    require(results["original"] == results["restored"] and counts[0] == counts[2], "restoration")
    return dict(base=BASE, files={k: dict(bytes=n, sha256=h) for k, (n, h) in PINS.items()},
                selection=dict(excluded=[1, 43], odd_tails=sorted(skipped), pairs=pairs,
                               episodes=len(ids), frames=len(ix), pair_count=len(pairs)),
                checked_source=dict(episodes=len(meta), frames=len(ref), fps=FPS),
                results=results, blue_misses=failure,
                episode_columns=["target", "donor", "frames", "original_flags", "swapped_flags",
                                 "restored_flags"],
                blue_by_episode=[[e, partner[e], meta[e]["length"], *hits]
                                 for e, hits in zip(ids, zip(*counts))])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("sample"))
    parser.add_argument("--fetch", action="store_true", help="download missing pinned inputs with curl")
    args = parser.parse_args()
    prepare(args.root, args.fetch)
    print(json.dumps(evaluate(args.root), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Unresolved:", str(exc)[:240], file=sys.stderr)
        sys.exit(2)
