"""AXIS-Bench, two v1.0 episodes. Run with --fetch to stage only, then without it.

Source: axis-bench/axis-bench (Apache-2.0). Data: Axis Robotics and contributors,
qvla-v1-corpus v1.0 (CC BY 4.0). Derived comparison only. See README.md.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

REV = "c4ac736a09e6d910639395fffcd7f7d5aa64c518"
DATA = "axisrobotics/qvla-v1-corpus"
TAG = "v1.0"
COMMIT = "8ee6724591070dd57f5eff75f4357978e42fdc05"
BASE = f"https://huggingface.co/datasets/{DATA}/resolve/{TAG}/"
MANIFEST = "b6c93486539f5ab060f34a9dd8129efac24b2cceff1d110d0c0d05342194bbf9"
TAIL = "f573ea12afb6348888306e03f6db935ec511c0116486bb45895ef02f869b8877"
SOURCE = "4eea96346ec503479369c01498eec1277edb6b61d8f12d0222d1c9e672cebae9"
CASES = [(880, 814253), (815, 1004160)]
FILES = {
    "axis_qvla": "__init__",
    "axis_qvla/core": "__init__ canon canonical",
    "axis_qvla/data": "__init__ episode_names lerobot_local convert_droid_actions",
    "axis_qvla/data/index": "__init__ ranges roots",
    "axis_qvla/labels": "__init__ contacts goals idle_filter phase pipeline progress resample reward",
    "axis_qvla/signals": "__init__ bundle compile exports imported legacy lerobot_files numerics otree planners program rowspace schema",
    "axis_qvla/signals/blocks": "__init__ awr schedule tags",
    "axis_qvla/signals/methods": "__init__ awr_chunk cfg_tags filtering random50 scaling_subsets schedule",
    "experiments/examples": "keep_top relabel",
}
PATHS = sorted([f"{d}/{m}.py" for d, names in FILES.items() for m in names.split()] +
               ["conf/signals/episode_body_names.json", "conf/release/SIGNALS.lock.json",
                "conf/signals/generators.json"])


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def gh(endpoint):
    return subprocess.check_output(
        ["gh", "api", "repos/axis-bench/axis-bench/git/" + endpoint,
         "-H", "Accept: application/vnd.github.raw+json"], stderr=subprocess.DEVNULL)


def source(root, fetch):
    if fetch and any(not (root / p).exists() for p in PATHS):
        tree = json.loads(gh(f"trees/{REV}?recursive=1"))
        assert tree["sha"] == REV and not tree["truncated"]
        blobs = {i["path"]: i for i in tree["tree"] if i["type"] == "blob"}
        for p in PATHS:
            f = root / p
            if f.exists():
                continue
            b = blobs[p]
            assert b["size"] < 400000
            raw = gh("blobs/" + b["sha"])
            assert len(raw) == b["size"]
            f.parent.mkdir(parents=True, exist_ok=True)
            with f.open("xb") as stream:
                stream.write(raw)
    digests = {p: sha256((root / p).read_bytes()) for p in PATHS}
    if sha256(json.dumps(digests, sort_keys=True).encode()) != SOURCE:
        raise ValueError("Unexpected AXIS source bytes")
    return digests


def stage(root, data, fetch):
    records = {}
    if fetch:
        refs = json.loads(subprocess.check_output(
            ["curl", "-q", "-fsSL", "--max-time", "20", "--max-filesize", "100000",
             "https://huggingface.co/api/datasets/" + DATA + "/refs"], stderr=subprocess.DEVNULL))
        assert any(t["name"] == TAG and t["targetCommit"] == COMMIT for t in refs["tags"])

    def get(path, digest, part=None):
        local = data / (path if part is None else path + ".tail4096")
        if fetch and not local.exists():
            args = ["curl", "-q", "-fsSL", "--max-time", "60", "--max-filesize",
                    "11000000" if part is None else "4096"]
            if part is not None:
                args += ["--range", part]
            raw = subprocess.check_output(args + [BASE + path], stderr=subprocess.DEVNULL)
            if sha256(raw) != digest:
                raise ValueError("Unexpected download for " + path)
            local.parent.mkdir(parents=True, exist_ok=True)
            with local.open("xb") as stream:
                stream.write(raw)
        raw = local.read_bytes()
        if sha256(raw) != digest:
            raise ValueError("Unexpected cached file for " + path)
        records[path] = dict(bytes=len(raw), sha256=digest)
        if part:
            records[path]["inclusive_byte_range"] = part
        return local

    man = json.loads(get("traces_sample/manifest.json", MANIFEST).read_text())
    for tid, aid in CASES:
        name = f"task_{tid}_attempt_{aid}"
        paths = [f"traces/{name}.jsonl", f"goals_per_attempt/{name}.json",
                 f"data/task_{tid}/checker_config.json"]
        paths += [f"corpus/task_{tid}/{p}" for p in (
            "data/chunk-000/file-000.parquet", "meta/episodes/chunk-000/file-000.parquet",
            "meta/info.json", "meta/tasks.parquet")]
        for p in paths:
            get("traces_sample/" + p, man["files"][p])
    lock = json.loads((root / "conf/release/SIGNALS.lock.json").read_text())
    by_id = {x["id"]: x for x in lock["files"]}
    signals = {}
    for name in ("lerobot.awr_flat_phase", "approach_aware.chunk.tags",
                 "approach_aware.chunk.schedule_drop_top50", "index.ranges"):
        item = by_id[name]
        signals[name] = get(item["path"], item["sha256"])
    # Only the balance constants at the end of this JSON are needed.
    item = by_id["approach_aware.chunk.awr_weights"]
    size = item["size"]
    tail = get(item["path"], TAIL, f"{size-4096}-{size-1}").read_bytes()
    provenance = json.loads(b'{"provenance":' + tail.rsplit(b'"provenance":', 1)[1])["provenance"]
    return man, signals, provenance, records


def grid(g, fps):
    f = g.frame_index.to_numpy()
    if (g.episode_index.nunique() != 1 or not np.array_equal(f, np.arange(len(g)))
            or not np.allclose(g.timestamp, f / fps, rtol=0, atol=1e-6)):
        raise ValueError("Episode, frame index or timestamp mismatch")


def read_episode(sample, task, aid):
    tid = task["task_id"]
    ep, = task["episodes"]
    assert ep["attempt_id"] == aid and ep["episode_index"] == 0
    folder = sample / f"corpus/task_{tid}"
    info = json.loads((folder / "meta/info.json").read_text())
    meta = pd.read_parquet(folder / "meta/episodes/chunk-000/file-000.parquet")
    assert len(meta) == 1 and info["fps"] == 15 and info["total_episodes"] == 1
    m = meta.iloc[0]
    assert (m.attempt_id, m.episode_index, m.dataset_from_index, m.dataset_to_index) == (aid, 0, 0, ep["length"])
    g = pd.read_parquet(folder / "data/chunk-000/file-000.parquet")
    assert len(g) == ep["length"] == m.length == info["total_frames"]
    assert np.array_equal(g["index"], np.arange(len(g))) and (g.episode_index == 0).all()
    grid(g, info["fps"])
    for bad in (g.drop(index=97), g.assign(timestamp=g.timestamp + 0.5 / 15)):
        try:
            grid(bad, 15)
        except ValueError:
            continue
        raise AssertionError("Bad grid accepted")
    key = awr.episode_key(tid, 0)
    names, obj = bindings[key]
    assert names == list(m.body_names) and obj == m.object_body
    t = sample / f"traces/task_{tid}_attempt_{aid}.jsonl"
    goals = json.loads((sample / "goals_per_attempt" / (t.stem + ".json")).read_text())
    states = pipeline.trace_states(t)
    times = np.array([s["sim_time"] for s in states])
    np.testing.assert_allclose(np.diff(times), .2, atol=1e-10, rtol=0)
    cols = pipeline.label_episode(states, goals, n_rows=len(g), trace_path=t)
    assert not set(CONTACT_COLUMNS).intersection(cols)
    assert set(CONTACT_COLUMNS).issubset(g) and not g[list(CONTACT_COLUMNS)].isna().any().any()
    assert cols["body_names"] == names and cols["target_body"] == obj
    np.testing.assert_allclose(cols["reward"], g.reward, rtol=0, atol=1e-12)
    for c in ("is_anchor", "reward_valid", "success"):
        np.testing.assert_array_equal(cols[c], g[c])
    for c in ("observation.body_pose", "observation.eef_pose", "observation.joint_qpos"):
        matrix = np.stack(g[c])
        assert matrix.dtype == np.float32
        np.testing.assert_array_equal(np.asarray(cols[c]).reshape(len(g), -1).astype("f4"), matrix)
    a, v = np.asarray(g.is_anchor), np.asarray(g.reward_valid)
    assert np.array_equal(np.flatnonzero(a), np.rint((times - times[0]) * 15).astype(int) + 2)
    distances = np.linalg.norm(np.stack(g["observation.body_pose"]).reshape(len(g), -1, 7)[:, names.index(obj), :3]
                               - np.stack(g["observation.eef_pose"])[:, :3], axis=1)
    details = dict(task=tid, attempt=aid, episode=0, frames=len(g), states=len(states), object_body=obj,
                   anchors=int(a.sum()), valid=int(v.sum()), valid_nonanchors=int((v & ~a).sum()),
                   invalid_anchors=np.flatnonzero(a & ~v).tolist(),
                   valid_first_last=np.flatnonzero(v)[[0, -1]].tolist(),
                   approach_m_at_98=float(distances[0] - distances[98]),
                   approach_m_at_96=float(distances[0] - distances[96]),
                   grid_max_abs_seconds=float(abs(g.timestamp - g.frame_index / 15).max()),
                   reward_max_abs_error=float(np.max(abs(cols["reward"] - g.reward))),
                   anchor_success_valid_and_float32_geometry_match=True,
                   no_scene_contact_columns=[], gap_and_half_frame_error_rejected=True)
    return g, dict(body_names=names, object_body=obj), details


def clocks(g):
    # Test three actual anchors in their own order. Map the start back to render time.
    anchors = np.flatnonzero(g.is_anchor)
    mask = phase.target_contact(g)
    start = phase.first_contact(mask, phase.MIN_RUN)
    j = phase.first_contact(mask[anchors], phase.MIN_RUN)
    assert start is not None and j is not None
    onset = int(anchors[j])
    # A separate, plausible multi-rate import: last anchor flag held to the next.
    # Leave the prefix without a predecessor alone. It has no target contact here.
    held = g.copy()
    assert not mask[:anchors[0]].any()
    last = np.maximum.accumulate(np.where(g.is_anchor, np.arange(len(g)), -1))
    last[:anchors[0]] = np.arange(anchors[0])
    for c in phase.TARGET_CONTACT:
        held[c] = g[c].to_numpy()[last]
    grid(held, 15)
    # A valid timestamp grid alone cannot distinguish the two readings.
    pd.testing.assert_frame_equal(g.drop(columns=list(phase.TARGET_CONTACT)),
                                  held.drop(columns=list(phase.TARGET_CONTACT)))
    assert phase.first_contact(phase.target_contact(held), phase.MIN_RUN) == onset
    assert np.all(mask[start:start+3]) and np.all(mask[anchors[j:j+3]])
    return held, dict(render_run=list(range(start, start+3)), anchor_run=anchors[j:j+3].tolist(),
                      hold_changed_target_or=np.flatnonzero(mask != phase.target_contact(held)).tolist())


def score(g, meta):
    # Follow test_the_sample_episodes_reproduce_the_locked_chunk_weights_and_ranges.
    curve, t = phase.phase_reward(g, meta)
    valid = g.reward_valid.to_numpy(bool)
    delta, fit = chunk.phase_delta_clamped(curve, t, 10)
    neutral = chunk._neutralised_mask_clamped(valid, t, 10)
    delta[:t] *= scales["scale1"]
    delta[t:] *= scales["scale2"]
    w = np.where(neutral, 1., awr.awr_weight(delta, 10., 2.)).astype("f4")
    return dict(t=int(t), curve=curve, w=w, scaled=delta, neutral=neutral, fit=fit)


def tutorial(tmp, sample, task, g, held, meta, key, spans, pair):
    # Temporary single-task manifest. Original trace, goal and checker bytes are untouched.
    tid = task["task_id"]
    (tmp / "manifest.json").write_text(json.dumps({"tasks": [task]}))
    for p in ("traces", "goals_per_attempt", "data"):
        (tmp / p).symlink_to((sample / p).resolve(), target_is_directory=True)
    (task_id, ep, pub, reach, valid), = relabel(tmp)
    assert (task_id, ep) == (tid, 0)
    np.testing.assert_allclose(pub, g.reward, atol=1e-12, rtol=0)
    np.testing.assert_array_equal(valid, g.reward_valid)
    reach_scores = awr.build_episode_weights(tid, ep, reach, valid)

    def from_stored(d):
        cols = {"body_names": meta["body_names"],
                "observation.body_pose": np.stack(d["observation.body_pose"]).reshape(len(d), -1, 7)}
        return reach_reward(cols, meta["object_body"])

    np.testing.assert_array_equal(from_stored(g), from_stored(held))
    np.testing.assert_array_equal(awr.build_episode_weights(tid, ep, from_stored(g), valid).weights,
                                  awr.build_episode_weights(tid, ep, from_stored(held), valid).weights)
    np.testing.assert_allclose(from_stored(g), reach, rtol=0, atol=1e-6)
    # Separately exercise the example composition on a complete one-task row space.
    rootfile, rangefile = tmp / "roots.json", tmp / "ranges.json"
    rootfile.write_text(json.dumps({"version": 2, "base": ".", "roots": {str(tid): f"task_{tid}"}}))
    rangefile.write_text(json.dumps({key: spans}))
    rs = build_rowspace(name="one", corpus=sample / "corpus", roots_file=rootfile,
                        ranges_file=rangefile, roots_path=rootfile.name, ranges_path=rangefile.name,
                        source="traces_sample")

    def compile_scores(episode, name):
        path = tmp / "scores.json"
        awr.write_manifest(path, iter([episode]), reward_id=name, tau=10., cap=2., horizon=10)
        scores = ImportedScores.from_json(path)
        method = keep_top(.5)
        selected = method.selector.select(scores.values(), rs)
        bundle, controls = compile_program(method, scores, rs, Budget(100, 2), 42)
        assert len(controls) == 1
        chosen = np.unique(bundle.plan)
        np.testing.assert_array_equal(chosen, np.concatenate(selected.blocks))
        return chosen, controls[0].plan

    reach_rows, control = compile_scores(reach_scores, "example.reach")
    result = [compile_scores(awr.EpisodeWeights(key, x["w"], int(x["neutral"].sum())),
                             "phase") for x in pair]
    for _, other in result:
        np.testing.assert_array_equal(control, other)
    a, b = (out[0] for out in result)
    assert len(a) == len(b) == rs.n_trainable // 2
    return dict(reach_mean=float(reach.mean()), reach_masked=reach_scores.n_neutral,
                reach_kept=len(reach_rows), stored_pose_reach_unchanged=True,
                phase_kept_each=len(a), phase_added=np.setdiff1d(b, a).tolist(),
                phase_removed=np.setdiff1d(a, b).tolist(), random_control_unchanged=True)


def load_array(path, key):
    with np.load(path, allow_pickle=False) as z:
        meta = json.loads(str(z["meta"])) if "meta" in z.files else None
        return z[key], meta


def decisions(weights):
    # All three primitives concatenate their blocks before ranking, drawing or
    # masking. One ordered vector preserves tie order and the dropout stream.
    w = weights[train]
    keep = schedule.top_fraction_mask([w], .5)[0]
    bins = row_quality_bins([w])
    tag, _ = dense_tags_rowwise([train], bins, n_rows=len(weights), seed=tag_meta["seed"])
    plan = schedule.draw_schedule([train[keep]], mode="drop_top",
                                  total_steps=plan_meta["total_steps"],
                                  batch=plan_meta["batch"], seed=plan_meta["seed"])
    return dict(keep=keep, bins=bins[0], tag=tag, plan=plan)


def location(key, g):
    # Rank trainable rows by numeric (task, episode, frame), then locate those
    # ranks in the finite part of the locked flat weights. No inferred file order.
    spans = ranges[key]
    frames = np.concatenate([np.arange(lo, hi) for lo, hi in spans])
    pos = offsets[key]
    ids = train[pos:pos+len(frames)]
    base = int(ids[0] - frames[0])
    np.testing.assert_array_equal(ids, base + frames)
    np.testing.assert_array_equal(np.flatnonzero(np.isfinite(flat[base:base+len(g)])), frames)
    return frames, pos, ids, base


def compare(task, aid, sample):
    tid = task["task_id"]
    key = awr.episode_key(tid, 0)
    g, meta, report = read_episode(sample, task, aid)
    held, clock = clocks(g)
    report.update(clock)
    # Directly require a run on three anchors. For these cases its mapped start
    # also starts a full run. Check equivalence without interpolating a Boolean.
    qualified = g.copy()
    qualified.loc[qualified.frame_index < clock["anchor_run"][0], list(phase.TARGET_CONTACT)] = False
    # Only the phase detector sees this gate. Its other inputs stay on the original grid.
    pair = [score(x, meta) for x in (g, qualified)]
    a, b = pair
    assert (a["t"], b["t"]) == (clock["render_run"][0], clock["anchor_run"][0])
    assert not np.any(phase.target_contact(qualified)[:b["t"]])
    assert np.all(phase.target_contact(qualified)[b["t"]:b["t"]+3])
    latest = score(held, meta)
    assert latest["t"] == b["t"]
    np.testing.assert_array_equal(latest["curve"], b["curve"])
    np.testing.assert_array_equal(latest["w"], b["w"])
    report["anchor_gate_changed_target_or"] = np.flatnonzero(
        phase.target_contact(g) != phase.target_contact(qualified)).tolist()
    report["latest_anchor_hold_matches_gate_curve_and_weights"] = True
    assert task_ranges(sample / f"corpus/task_{tid}") == {key: ranges[key]}
    frames, pos, ids, base = location(key, g)
    np.testing.assert_array_equal(flat[ids], a["w"][frames])
    with tempfile.TemporaryDirectory(dir=".") as scratch:
        local = tutorial(Path(scratch), sample, task, g, held, meta, key, ranges[key], pair)
    altered = flat.copy()
    altered[ids] = b["w"][frames]
    other = decisions(altered)
    for d in (baseline, other):
        assert d["keep"].sum() == len(train)//2
        np.testing.assert_array_equal(np.unique(d["plan"]), train[d["keep"]])
    np.testing.assert_array_equal(baseline["tag"] == 0, other["tag"] == 0)
    diff = {k:int(np.sum(baseline[k] != other[k])) for k in ("keep", "bins", "tag")}
    old, new = baseline["keep"], other["keep"]
    gained, lost = train[new & ~old], train[old & ~new]
    if tid == 880:
        assert (a["t"], b["t"]) == (96, 98)
        assert clock["hold_changed_target_or"] == [96, 97]
        assert report["anchor_gate_changed_target_or"] == [96, 97]
        assert g.contact_target_finger.iloc[96:99].all()
        assert g.is_anchor.iloc[96:99].tolist() == [False, False, True]
        assert not a["neutral"][93:96].any() and not b["neutral"][93:96].any()
        assert a["w"][95] == b["w"][95] == 1 and not old[pos+95] and not new[pos+95]
        assert not a["fit"][93] and b["fit"][93]
        np.testing.assert_array_equal(gained, [base+93, base+94])
        assert {93, 94}.issubset(local["phase_added"])
        assert g.reward_valid.iloc[93:105].all()
        for i in (93, 94):
            assert (a["w"][i], b["w"][i]) == (1., 2.)
            assert (int(np.sum(published_plan == base+i)), int(np.sum(other["plan"] == base+i))) == (0, 2)
            assert (baseline["tag"][base+i], other["tag"][base+i]) == (1, 5)
    else:
        assert a["t"] == b["t"] == 98 and not any(diff.values())
        np.testing.assert_array_equal(a["w"], b["w"])
        np.testing.assert_array_equal(baseline["plan"], other["plan"])

    def detail(i, x, d):
        end = min(i+9, x["t"]-1) if i < x["t"] else min(i+9, len(g)-1)
        j = pos + np.searchsorted(frames, i)
        assert train[j] == base+i
        return dict(window_end=end, span=end-i, fit_ok=bool(x["fit"][i]),
                    validity_masked=bool(x["neutral"][i]), delta_scaled=float(x["scaled"][i]),
                    weight=float(x["w"][i]), keep=bool(d["keep"][j]), bin=int(d["bins"][j]),
                    tag=int(d["tag"][base+i]), draws=int(np.sum(d["plan"] == base+i)))

    report.update(boundaries=[a["t"], b["t"]], trainable_spans=ranges[key], flat_base=base,
                  first_trainable_rank=pos, trainable_weight_matches=len(ids),
                  changed_weights=int((a["w"] != b["w"]).sum()),
                  changed_trainable_weights=int((flat[ids] != altered[ids]).sum()),
                  global_changed_counts=diff, global_added_flat=gained.tolist(),
                  global_removed_flat=lost.tolist(), one_task_example=local,
                  probes=[dict(frame=i, flat=base+i, anchor=bool(g.is_anchor.iloc[i]),
                               reward_valid=bool(g.reward_valid.iloc[i]),
                               published=detail(i, a, baseline), alternative=detail(i, b, other))
                          for i in (92, 93, 94, 95, 96, 97, 98)])
    return report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without optimization so every assertion runs")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--axis", type=Path, default=Path("axis-source"))
    ap.add_argument("--data", type=Path, default=Path("qvla-v1-corpus"))
    ap.add_argument("--fetch", action="store_true", help="Stage missing public files only, then exit")
    args = ap.parse_args()
    root, data = args.axis.resolve(), args.data.resolve()
    sources = source(root, args.fetch)
    man, files, provenance, records = stage(root, data, args.fetch)
    if args.fetch:
        print(f"Verified {len(sources)} source and {len(records)} dataset inputs")
        sys.exit(0)

    sys.path.insert(0, str(root))
    import numpy as np
    import pandas as pd
    import pyarrow
    import scipy
    from axis_qvla.data import episode_names
    from axis_qvla.data.index.ranges import task_ranges
    from axis_qvla.labels import phase, pipeline
    from axis_qvla.labels.contacts import CONTACT_COLUMNS
    from axis_qvla.signals.blocks import awr, schedule
    from axis_qvla.signals.blocks.tags import dense_tags_rowwise
    from axis_qvla.signals.compile import compile_program
    from axis_qvla.signals.imported import ImportedScores
    from axis_qvla.signals.methods import awr_chunk as chunk
    from axis_qvla.signals.methods.cfg_tags import row_quality_bins
    from axis_qvla.signals.rowspace import build_rowspace
    from axis_qvla.signals.schema import Budget
    from experiments.examples.keep_top import keep_top
    from experiments.examples.relabel import reach_reward, relabel

    assert phase.MIN_RUN == 3 and phase.phase_reward is chunk.phase_reward
    assert chunk.MIN_WINDOW_FRAMES == 3 and pipeline.RENDER_FPS == 15.0
    assert phase.first_contact(np.array([False, True, True, False]), 3) is None
    assert phase.first_contact(np.array([False, True, True, True]), 3) == 1
    assert phase.first_contact(phase.target_contact(pd.DataFrame({
        "contact_target_finger": [True, False, True],
        "contact_target_eef": [False, True, False]})), 3) == 0
    gen = json.loads((root / "conf/signals/generators.json").read_text())
    bindings = episode_names.load_table(root / "conf/signals/episode_body_names.json")
    assert episode_names.table_digest(bindings) == gen["inputs"]["episode_names"]["reward_input_sha256"]
    assert provenance["params"] == dict(binding="names", cap=2., tau=10., horizon=10, phase_balanced=True)
    scales = provenance["phase_balance"]
    flat, _ = load_array(files["lerobot.awr_flat_phase"], "weights")
    published_tags, tag_meta = load_array(files["approach_aware.chunk.tags"], "tag")
    published_plan, plan_meta = load_array(files["approach_aware.chunk.schedule_drop_top50"], "rows")
    assert tag_meta["granularity"] == "row" and plan_meta["keep_fraction"] == .5
    assert tag_meta["seed"] == plan_meta["seed"] == 0
    assert plan_meta["mode"] == "drop_top" and tag_meta["reward_id"] == plan_meta["reward_id"] == "phase"
    train = np.flatnonzero(np.isfinite(flat))
    np.testing.assert_array_equal(train, np.flatnonzero(published_tags != 255))
    ranges = json.loads(files["index.ranges"].read_text())
    assert set(ranges) == set(bindings)
    offsets, total = {}, 0
    for key in sorted(ranges, key=episode_names.key_order):
        offsets[key] = total
        total += sum(hi-lo for lo, hi in ranges[key])
    assert len(train) == total == 1319784
    baseline = decisions(flat)
    np.testing.assert_array_equal(baseline["plan"], published_plan)
    np.testing.assert_array_equal(baseline["tag"], published_tags)
    tasks = {t["task_id"]: t for t in man["tasks"]}
    reports = [compare(tasks[t], aid, data / "traces_sample") for t, aid in CASES]
    for name, mod in list(sys.modules.items()):
        if name.startswith(("axis_qvla.", "experiments.examples.")) and getattr(mod, "__file__", None):
            assert Path(mod.__file__).resolve().relative_to(root).as_posix() in sources
    print(json.dumps(dict(
        axis_commit=REV, source_set_sha256=SOURCE, dataset=DATA, tag=TAG, dataset_commit=COMMIT,
        attribution="Axis Robotics and community contributors, CC BY 4.0. Derived comparison.",
        versions=dict(python=platform.python_version(), numpy=np.__version__, pandas=pd.__version__,
                      pyarrow=pyarrow.__version__, scipy=scipy.__version__),
        comparison="Published run vs first three positive anchors mapped to the render grid, one episode at a time. Holding the latest anchor flags gives the same boundaries here. Released scales fixed.",
        phase_provenance=provenance, global_check=dict(seed=0, trainable=total, kept=total//2,
            plan_shape=list(published_plan.shape), plan_entries_matched=int(published_plan.size),
            tag_entries_matched=len(published_tags), methods_separate=True),
        example_check=dict(seed=42, steps=100, batch=2, keep=.5, unit="one complete task at a time"),
        cases=reports, dataset_inputs=records, source_sha256=sources,
        dataset_input_bytes=sum(x["bytes"] for x in records.values()),
        references=dict(code=f"https://github.com/axis-bench/axis-bench/tree/{REV}",
                        sample=f"https://huggingface.co/datasets/{DATA}/tree/{TAG}/traces_sample",
                        license=f"https://huggingface.co/datasets/{DATA}/blob/{TAG}/LICENSE",
                        independent_grid="https://www.openrobotics.dev/blog/lerobot",
                        independent_alignment="https://rerun.com/docs/train/lerobot_export",
                        independent_case="https://roboskin.ai/guides/lerobot-dataset-format")),
        indent=2, allow_nan=False))
