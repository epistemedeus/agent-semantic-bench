"""Check the two Quiet Fault button samples with PyAV. Offline by default."""
import argparse
import csv
from fractions import Fraction
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["HDF5_PLUGIN_PATH"] = "/dev/null"
import av
import h5py
import numpy as np

BASE = "https://huggingface.co/datasets/epistemedeus/quiet-fault/resolve/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10/"
PINS = {
    "LICENSE": (1067, "666ddfed2086ffba2713729245f7267792116cc7a4bcaa543e276a908f24c021"),
    "frames.json": (7668, "a17f3a3899ff8eb2ec97f105944322a7dd947c0c215d7fd0d21b8dae0ab890fe"),
    "episodes.csv": (553, "4a41d09ffefb487036e44a0de4a8e4d1de3cd54dc6c07191c20b0017102dcf56"),
    "sample.h5": (601018, "d51d56960a13c6347e7ec03b95d683e9a4c16dd13b889d04ed38af5dc633eeb6"),
    "e00.mp4": (196754, "60591950597929dd2743bc4fa1647c6b6f685a215cf945cef220041b69d66b91"),
    "e01.mp4": (156467, "92d89d03ce90142d79ad6a127da997fa54c4e9c9530736a2e20f678ecb352997"),
}
# Receiver's two approved edits. Never derive these from a sidecar or candidate.
EDITS = {"old": {"e00": 0, "e01": 11}, "new": {"e00": 11, "e01": 0}}
START = {"e00": 315, "e01": 234}
W, J = 11, 8
OPTS = {"preset": "veryfast", "x264-params": "keyint=1:threads=1:asm=0"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sequence(arrays):
    h = hashlib.sha256()
    for a in arrays:
        h.update(a)
    return h.hexdigest()


def inputs(root, fetch):
    files = {}
    for name, (size, sha) in PINS.items():
        path = root / name
        if not path.exists() and fetch:
            root.mkdir(exist_ok=True, parents=True)
            with NamedTemporaryFile(dir=root) as tmp:
                rc = subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https",
                                     "--proto-redir", "=https", "--max-time", "90",
                                     "--max-filesize", str(size), BASE + name], stdout=tmp).returncode
                need(rc == 0 and digest(Path(tmp.name).read_bytes()) == sha, "fetch failed " + name)
                os.link(tmp.name, path)
        need(path.is_file() and path.stat().st_size == size, "missing or wrong size " + name)
        files[name] = path.read_bytes()
        need(digest(files[name]) == sha, "wrong hash " + name)
    return files


def video(data):
    c = av.open(io.BytesIO(data), format="mp4")
    need(len(c.streams) == len(c.streams.video) == 1, "expected one video")
    s = c.streams.video[0]
    need((s.width, s.height, s.codec_context.name) == (960, 540, "h264"), "video profile")
    s.thread_count = 1
    return c


def ms(x, base):
    t = 1000*x*base
    need(t.denominator == 1, "sub-ms clock")
    return int(t)


def planes(frame):
    need((frame.width, frame.height, frame.format.name) == (960, 540, "yuv420p"), "frame format")
    return frame.to_ndarray(format="yuv420p")


def source(files):
    meta = json.loads(files["frames.json"])
    rows = list(csv.DictReader(io.StringIO(files["episodes.csv"].decode())))
    need(meta["seed"] == 46000 and meta["target"] == 0, "fixture")
    for name in ("episodes.csv", "sample.h5"):
        need(meta["sha256"][name] == digest(files[name]), name)
    facts, pixels, action = {}, {}, {}
    with h5py.File(io.BytesIO(files["sample.h5"]), "r") as h:
        for e, first in START.items():
            m, g = meta["episodes"][e], h[e]
            r, = [r for r in rows if r["group"] == "/" + e]
            a = g.attrs
            n = m["ticks"]
            t = g["time_ms"][:]
            action[e] = g["action"][:]
            need(np.array_equal(t, 1200 + np.arange(n)) and action[e].shape == (n, 3)
                 and np.isfinite(action[e]).all(), "action clock")
            need(int(r["pair"]) == a["seed"] == 46000 and int(r["target"]) == a["target"] == 0
                 and r["controller"] == a["controller"] == m["controller"]
                 and int(float(r["duration_s"])*1000 + .5) == n
                 and n+1200 == m["end_ms"] == round(a["end_s"]*1000), "episode")
            buttons = np.flatnonzero(a["button_contact"] & (a["button_min_m"] < -.003)).tolist()
            b, = buttons
            need(str(b) == r["pressed"] == a["pressed"] == r["contact"] and b == m["pressed"]
                 and b == (0 if e == "e00" else 3) and r["outcome"] == a["outcome"] == m["outcome"]
                 == ("success" if b == 0 else "failure")
                 and np.array_equal(a["contact_steps"], m["contact_ticks"])
                 and np.array_equal(a["button_min_m"], m["button_min_m"]), "button")
            cross = int(a["first_cross_ms"][b])
            ci = cross - 1201
            contact = m["contact"]["square" if b == 3 else "key0"]
            f = m["deepest_frame"]
            i = min(40*f+39, n-1)
            need(f == first+J and f in contact["sampled_frames"]
                 and contact["first_action"] <= ci <= i <= contact["last_action"]
                 and ci == m["first_cross_action"] and cross == m["first_cross_post_ms"]
                 and g["obs/touch"][i] > 0 and contact["last_action"] < i+40
                 and m["first_sample_below_threshold"] == ci//40
                 and g["obs/touch"][i+40] == 0, "contact or crossing")
            data = files[e+".mp4"]
            need(m["video_sha256"] == digest(data), "video pin")
            with video(data) as c:
                s = c.streams.video[0]
                need(ms(s.duration, s.time_base) == n, "source duration")
                count = 0
                for k, frame in enumerate(c.decode(video=0)):
                    dur = ms(frame.duration, frame.time_base)
                    need(ms(frame.pts, frame.time_base) == k*40 and dur == min(n-40*k, 40)
                         and dur > 0, "source grid")
                    if first-2 <= k < first+W+2:
                        pixels[e, k] = planes(frame)
                    if k == f:
                        pts = ms(frame.pts, frame.time_base)
                    count += 1
                need(count == m["frames"] == (n+39)//40 and dur == m["last_duration_ms"], "tail")
            facts[e] = dict(frames=count, ticks=n, last_ms=dur, controller=r["controller"],
                            target=0, pressed=b, outcome=r["outcome"], contact=contact,
                            first_cross_action=ci, cross_pose_ms=cross, deepest_f=f,
                            next_f=f+1, next_action=i+40, next_touch_N=float(g["obs/touch"][i+40]),
                            first_sample_below=m["first_sample_below_threshold"],
                            pts_ms=pts, action=i, step_ms=int(t[i]), pose_ms=int(t[i])+1,
                            action_vector=action[e][i].tolist(), touch_N=float(g["obs/touch"][i]),
                            previous_f_same_action=bool(np.array_equal(action[e][i-40], action[e][i])),
                            previous_f_different_yuv_bytes=int(np.count_nonzero(pixels[e, f-1] != pixels[e, f])))
    return facts, pixels, action


def encode(arrays, crf, origin=5):
    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as mux:
        s = mux.add_stream("libx264", rate=25)
        s.width, s.height, s.pix_fmt, s.thread_count = 960, 540, "yuv420p", 1
        s.options = dict(OPTS, crf=str(crf))
        for j, a in enumerate(arrays):
            f = av.VideoFrame.from_ndarray(a, format="yuv420p")
            f.pts, f.time_base = origin+j, Fraction(1, 25)
            for packet in s.encode(f):
                mux.mux(packet)
        for packet in s.encode():
            mux.mux(packet)
    return out.getvalue()


def scan(data, color=True):
    grid, hashes, rgb = [], [], []
    with video(data) as c:
        s = c.streams.video[0]
        duration = ms(s.duration, s.time_base)
        for frame in c.decode(video=0):
            need(len(grid) < 2*W and frame.time_base == s.time_base, "extra frame or time base")
            grid.append((frame.pts, ms(frame.pts, frame.time_base), ms(frame.duration, frame.time_base)))
            hashes.append(digest(planes(frame)))
            if color:
                rgb.append(digest(frame.to_ndarray(format="rgb24")))
        need(len(grid) == 2*W, "incomplete video")
        return dict(grid=grid, tb=str(s.time_base), duration=duration, hashes=hashes, rgb=rgb)


def reference(pixels, layout, q):
    def convert(arrays):
        if not q:
            return list(map(digest, arrays))
        return scan(encode(arrays, q), color=False)["hashes"]

    order = sorted(START, key=EDITS[layout].get)
    arrays = [pixels[e, START[e]+j] for e in order for j in range(W)]
    hashes = convert(arrays)
    reverse = convert(arrays[W:]+arrays[:W])
    # Compare a substitution at the same output slot. A codec can depend on position.
    collisions = {}
    for e in order:
        k = EDITS[layout][e]+J
        collisions[e] = []
        for d in (-1, 1):
            variant = arrays.copy()
            variant[k] = arrays[k+d]
            if convert(variant)[k] == hashes[k]:
                collisions[e].append(d)
    return hashes, reverse, collisions


def cue(image):
    # Fixed camera and two candidate buttons only. Coordinates from the source pair.
    if image.shape != (540, 960, 3):
        return None, None, None
    near, far = [int(image[y-5:y+5, x-5:x+5, 0].sum()) for x, y in [(534, 451), (710, 284)]]
    return near/100, far/100, 0 if near < far else 3 if far < near else None


def read_sample(data, tick, actions, e, i, crop):
    # Reopen and seek as a consumer. Use the returned frame's own time and bytes.
    with video(data) as c:
        s = c.streams.video[0]
        c.seek(tick, stream=s, backward=True)
        frame = next(f for f in c.decode(video=0) if f.pts >= tick)
        im = frame.to_ndarray(format="rgb24")
        loaded = im[:220] if crop else im
        return dict(tick=frame.pts, ms=ms(frame.pts, frame.time_base), yuv=digest(planes(frame)),
                    rgb=digest(im), loaded=digest(loaded), cue=cue(loaded), i=i, vector=actions[e][i])


def parse_claims(raw):
    def unique(pairs):
        need(len(pairs) == len(dict(pairs)), "duplicate claim")
        return dict(pairs)
    claim = json.loads(raw, object_pairs_hook=unique)
    need(isinstance(claim, dict) and claim.keys() <= START.keys(), "claim keys")
    for e, vals in claim.items():
        need(isinstance(vals, list) and len(vals) == 5 and vals[0] == "batch.mp4"
             and all(type(v) is int for v in vals[1:]) and 0 <= vals[1] <= W
             and 0 <= vals[2] and 0 <= vals[3] and vals[4] in range(4), "claim row " + e)
    return claim


def check(data, claim, layout, oracle, facts, source_hashes, actions, seek=None, crop=False):
    """Only the receiver's contract, delivered bytes, declared rows and reader output enter here."""
    if layout:
        ref, reverse, collisions = oracle
    stream = scan(data)
    grid, hashes = stream["grid"], stream["hashes"]
    ticks = {x[0]: j for j, x in enumerate(grid)}
    need(len(ticks) == 2*W, "duplicate PTS")
    cadence = stream["duration"] == 880 and all(
        (t-grid[0][1], d) == (40*k, 40) for k, (_, t, d) in enumerate(grid))
    clock = cadence and grid[0][1] == 200
    results = {}
    for e, first in START.items():
        record = facts[e]
        i, b = record["action"], record["pressed"]
        offset = EDITS[layout][e] if layout else None
        row = claim.get(e)
        want = offset+J if layout else None
        match = alias = opposite = lag = same_slot = None
        camera = "no_plan"
        if layout:
            segment = hashes[offset:offset+W]
            lag = [sum(h == source_hashes[e, first+j+l] for j, h in enumerate(segment))
                   for l in range(-2, 3)]
            opposite = sum(h == reverse[offset+j] for j, h in enumerate(segment))
            same_slot = collisions[e]
            match = sum(h == ref[offset+j] for j, h in enumerate(segment))
            alias = [j for j, h in enumerate(ref) if h == ref[want]]
            if not clock:
                camera = "clock"
            elif match != W:
                camera = "opposite" if opposite == W else "lag" if W in lag[:2]+lag[3:] else "unmatched"
            elif len(alias) > 1 or same_slot:
                camera = "ambiguous"
            else:
                camera = "bound"
        good_map = bool(layout and row == ["batch.mp4", offset, first, i, b])
        loaded_slot = stamp = actual_ms = ai = same_value = same_pixels = None
        near = far = pick = loaded_digest = None
        binding = False
        if row is not None:
            _, start, _, ai, _ = row
            need(ai < len(actions[e]), "action out of range")
            requested = start + J + (seek or {}).get(e, 0)
            need(0 <= requested < len(grid), "seek out of range")
            sample = read_sample(data, grid[requested][0], actions, e, ai, crop)
            stamp, actual_ms, ai = sample["tick"], sample["ms"], sample["i"]
            loaded_digest = sample["loaded"]
            loaded_slot = ticks[stamp]
            same_value = bool(np.array_equal(sample["vector"], actions[e][i]))
            near, far, pick = sample["cue"]
            if layout:
                same_pixels = sample["yuv"] == ref[want]
                binding = (loaded_slot == want and actual_ms == 200+40*want
                           and same_pixels and sample["rgb"] == stream["rgb"][want]
                           and same_value and ai == i)
        if not layout or not row:
            decision = "need_map"
        elif not good_map:
            decision = "map_conflict"
        elif camera in ("opposite", "lag", "clock"):
            decision = "repair_video"
        elif camera != "bound":
            decision = "review_" + camera
        elif not binding:
            decision = "repair_read"
        elif pick != b or sample["loaded"] != stream["rgb"][want]:
            decision = "review_view"
        else:
            decision = "use"
        results[e] = dict(want=want, clock=int(clock), raw_lag=lag, opposite=opposite,
                          reference_matches=match, ref_slots=alias, adjacent_alias=same_slot, camera=camera,
                          claim_ok=int(good_map), got=loaded_slot, pts=stamp, ms=actual_ms, action=ai,
                          same_command=same_value, same_yuv=same_pixels, read_ok=int(binding),
                          near_R=near, square_R=far, cue=pick, decision=decision, loaded_rgb_sha256=loaded_digest)
    return results, dict(video_sha256=digest(data), time_base=stream["tb"], count=len(grid),
                         first_pts=grid[0][0], last_pts=grid[-1][0], duration_ms=stream["duration"],
                         cadence_count_duration_ok=cadence, decoded_yuv_sha256=sequence(
                             bytes.fromhex(x) for x in hashes))


# Separate test producer. Fixed cuts, physical donor log and claims never set the oracle.
CLAIMS = {
    "A": {"e00": ["batch.mp4", 0, 315, 12959, 0], "e01": ["batch.mp4", 11, 234, 9719, 3]},
    "B": {"e00": ["batch.mp4", 11, 315, 12959, 0], "e01": ["batch.mp4", 0, 234, 9719, 3]},
    "absent": {},
    "early_action": {"e00": ["batch.mp4", 11, 315, 12919, 0], "e01": ["batch.mp4", 0, 234, 9719, 3]},
    "false_label": {"e00": ["batch.mp4", 11, 315, 12959, 0], "e01": ["batch.mp4", 0, 234, 9719, 0]},
}
CUTS = {
    "A": [("e00", 315), ("e01", 234)],
    "B": [("e01", 234), ("e00", 315)],
    "mixed": [("e01", 235), ("e00", 314)],
    "one": [("e01", 234), ("e00", 314)],
    "duplicate": [("e01", 234), ("e00", 315)],
}
# name, cut, actual CRF, declared map, receiver layout, reference CRF, seek offsets, crop, expected uses
CASES = [
    ("original_edit", "A", 0, "A", "old", 0, {}, False, "01"),
    ("regroup", "B", 0, "B", "new", 0, {}, False, "01"),
    ("allowed", "B", 18, "B", "new", 18, {}, False, "01"),
    ("swap", "A", 0, "B", "new", 0, {}, False, ""),
    ("swap_lossy", "A", 18, "B", "new", 18, {}, False, ""),
    ("no_claim", "B", 0, "absent", "new", 0, {}, False, ""),
    ("no_plan", "B", 0, "B", None, None, {}, False, ""),
    ("stale_claim", "B", 0, "A", "new", 0, {}, False, ""),
    ("stale_plan", "B", 0, "B", "old", 0, {}, False, ""),
    ("both_old_for_new", "A", 0, "A", "new", 0, {}, False, ""),
    ("mixed_lag", "mixed", 0, "B", "new", 0, {}, False, ""),
    ("one_early", "one", 0, "B", "new", 0, {}, False, "1"),
    ("late_origin", "B", 0, "B", "new", 0, {}, False, ""),
    ("early_read", "B", 0, "B", "new", 0, {"e00": -1}, False, "1"),
    ("early_row", "B", 0, "early_action", "new", 0, {}, False, "1"),
    ("wrong_label", "B", 0, "false_label", "new", 0, {}, False, "0"),
    ("crop", "B", 18, "B", "new", 18, {}, True, ""),
    ("alternate", "B", 23, "B", "new", 18, {}, False, ""),
    ("alternate_checked", "B", 23, "B", "new", 23, {}, False, "01"),
    ("alias", "B", 27, "B", "new", 27, {}, False, "1"),
    ("alias_read", "B", 27, "B", "new", 27, {"e00": -1}, False, "1"),
    ("alias_payload", "duplicate", 27, "B", "new", 27, {}, False, "1"),
    ("fixed", "B", 0, "B", "new", 0, {}, False, "01"),
]


def summary(rows):
    def counts(key):
        return {val: sum(r[key] == val for r in rows) for val in ["correct", "incorrect", "absent"]}
    used = [r for r in rows if r["decision"] == "use"]
    return dict(n=len(rows), loaded_pairs=counts("pair"), button_reads=counts("visual"),
                use=len(used), withheld=len(rows)-len(used),
                wrong_use=sum(r["pair"] != "correct" or r["visual"] != "correct" for r in used))


def experiment(facts, pixels, action):
    rows, receipts, refs, cache = [], {}, {}, {}
    source_hashes = {k: digest(v) for k, v in pixels.items()}
    for name, cut, q, sidecar, layout, approved, seek, crop, expected in CASES:
        key = (layout, approved)
        if layout and key not in refs:
            refs[key] = reference(pixels, *key)
        donors = [(e, k) for e, start in CUTS[cut] for k in range(start, start+11)]
        if cut == "duplicate":
            donors[19] = ("e00", 322)
        origin = 6 if name == "late_origin" else 5
        version = cut, q, origin
        if version not in cache or name == "fixed":
            cache[version] = encode([pixels[x] for x in donors], q, origin)
        raw = cache[version]
        claim = parse_claims(json.dumps(CLAIMS[sidecar]))
        result, scan_info = check(raw, claim, layout, refs.get(key), facts, source_hashes, action, seek, crop)
        need(scan_info["cadence_count_duration_ok"], name+" cadence")
        # Only score the checker after its decisions. Source identity by intervention, never by pixels.
        batch = []
        for e, r in result.items():
            donor = donors[r["got"]] if r["got"] is not None else None
            f = facts[e]
            correct = donor == (e, f["deepest_f"]) and r["action"] == f["action"]
            pair = "absent" if donor is None else "correct" if correct else "incorrect"
            visual = ("absent" if r["cue"] is None else
                      "correct" if r["cue"] == f["pressed"] else "incorrect")
            need((r["decision"] == "use") == (e[-1] in expected), name+" "+e+" "+r["decision"])
            batch.append(dict(case=name, target=e, **r, donor="%s.f%d" % donor if donor else None,
                              pair=pair, visual=visual))
        stats = summary(batch)
        need(stats["wrong_use"] == 0, name+" false use")
        receipts[name] = dict(cut=cut, crf=q, claim_id=sidecar, receiver_layout=layout,
                              reference_crf=approved, read_offsets=seek, crop=crop, **scan_info, **stats,
                              decision={e: r["decision"] for e, r in result.items()})
        rows.extend(batch)
    for a, b in (("regroup", "fixed"), ("alias", "alias_payload"), ("alternate", "alternate_checked")):
        need(receipts[a]["decoded_yuv_sha256"] == receipts[b]["decoded_yuv_sha256"], a+" vs "+b)
    by = {(r["case"], r["target"]): r for r in rows}
    for e in START:
        need(by["swap", e]["opposite"] == by["swap_lossy", e]["opposite"] == W
             and by["swap", e]["clock"] == 1, "swap")
        need(by["allowed", e]["raw_lag"][2] == 0 and by["allowed", e]["reference_matches"] == W,
             "reference conversion")
        need(by["mixed_lag", e]["raw_lag"][1 if e == "e00" else 3] == W, "mixed lag")
    need(by["wrong_label", "e01"]["read_ok"] and not by["wrong_label", "e01"]["claim_ok"]
         and all(by["crop", e]["read_ok"] and by["crop", e]["cue"] is None for e in START), "view")
    need(by["alias_read", "e00"]["same_yuv"] and not by["alias_read", "e00"]["read_ok"]
         and by["alias_payload", "e00"]["adjacent_alias"] == [-1]
         and by["early_row", "e00"]["same_command"], "hard negatives")
    output = io.StringIO()
    writer = csv.DictWriter(output, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: "|".join(map(str, v)) if isinstance(v, list) else v for k, v in r.items()})
    table = output.getvalue()
    evidence = dict(
        base=BASE, pins_bytes_sha256=PINS, episodes=facts, edits=EDITS, first_source_f=START,
        layout_units="first zero-based slot in batch.mp4, 11 frames each, target +8, PTS ms = 200+40*slot",
        claim_fields=["file", "first_slot", "first_source_f", "action_index", "pressed"],
        delivered_claims=CLAIMS, physical_cuts=CUTS, exception="duplicate replaces slot 19 by e00 f322",
        recipe=dict(codec="libx264", threads=1, fps=25, format="yuv420p", **OPTS),
        versions=dict(python=sys.version.split()[0], av=av.__version__, ffmpeg=av.library_versions,
                      numpy=np.__version__, h5py=h5py.__version__, hdf5=h5py.version.hdf5_version),
        reference_targets={f"{layout}_q{q}": {e: arr[pos+J] for e, pos in EDITS[layout].items()}
                           for (layout, q), (arr, _, _) in refs.items()},
        trials=receipts, aggregate=summary(rows), rows_sha256=digest(table.encode()),
        wrong_pair_with_expected_cue=sum(r["pair"] == "incorrect" and r["visual"] == "correct" for r in rows),
        alias_same_container=receipts["alias"]["video_sha256"] == receipts["alias_payload"]["video_sha256"])
    return table, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("sample"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--rows", action="store_true", help="emit per-window CSV instead of JSON")
    parser.add_argument("--check", type=Path, help="folder with this fixture's batch.mp4 and claims.json")
    parser.add_argument("--layout", choices=EDITS, help="independent receiver edit")
    parser.add_argument("--crf", type=int, choices=[0, 18, 23, 27], help="independent reference recipe")
    args = parser.parse_args()
    need((args.check is None and args.layout is None and args.crf is None) or
         (args.check is not None and args.layout and args.crf is not None and not args.rows),
         "use --check, --layout and --crf together without --rows")
    facts, pixels, action = source(inputs(args.root, args.fetch))
    if args.check is not None:
        path = args.check / "batch.mp4"
        sidecar = args.check / "claims.json"
        need(path.is_file() and path.stat().st_size <= 8_000_000, "check batch.mp4")
        need(not sidecar.exists() or (sidecar.is_file() and sidecar.stat().st_size <= 4096), "claims size")
        claim = parse_claims(sidecar.read_bytes()) if sidecar.exists() else {}
        ref = reference(pixels, args.layout, args.crf)
        rows, info = check(path.read_bytes(), claim, args.layout, ref, facts, {k: digest(v) for k, v in pixels.items()}, action)
        report = dict(layout=args.layout, reference_crf=args.crf, claims=claim, video=info, results=rows)
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0 if all(r["decision"] == "use" for r in rows.values()) else 1
    table, evidence = experiment(facts, pixels, action)
    if args.rows:
        sys.stdout.write(table)
    else:
        print(json.dumps(evidence, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("Unresolved", str(exc)[:200], file=sys.stderr)
        sys.exit(2)
