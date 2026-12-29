"""Read pinned local inputs only. Run python audit.py INPUT_DIR > results.json.
Use the filenames and HTTPS sources in evidence.json. Requires recover.py.
"""
import json
import sys
import platform
from pathlib import Path
import importlib.metadata as packages
import numpy as np
import pyarrow.parquet as pq
import shapely
from recover import (N, rows, check, boundaries, original, validate, coverage, labels,
                     invert, digest, ZIP, IMAGE, VIDEO, KEYS)


def count(v):
    return int(np.count_nonzero(v))


def compare(a, b):
    d = np.abs(a.astype(float) - b)
    return dict(unequal=count(d), mae=float(d.mean()), maximum=float(d.max()))


def summary(t, starts):
    y = t["next.reward"]
    peaks = np.maximum.reduceat(y, starts)
    return dict(success_rows=np.flatnonzero(t["next.success"]).tolist(),
                exact_one_rows=np.flatnonzero(y == 1).tolist(),
                reward_mean=float(y.mean()), mean_episode_max=float(peaks.mean()),
                max=float(y.max()), episodes_max_reward_ge_090=count(peaks >= .90),
                episodes_max_reward_ge_095=count(peaks >= .95))


def metadata(path, starts, ends, t):
    fields = {"episode_index": np.arange(len(ends)), "dataset_from_index": starts,
              "dataset_to_index": ends, "length": ends-starts,
              "data/chunk_index": np.zeros(len(ends)), "data/file_index": np.zeros(len(ends))}
    for key in ["next.reward", "next.success", "next.done"]:
        fields["stats/"+key+"/max"] = np.maximum.reduceat(t[key], starts)[:, None]
    m = pq.read_table(path, columns=list(fields))
    for k, expected in fields.items():
        check(np.asarray(m[k].to_pylist()), expected, k)
    return list(fields)


def controls(c, y, starts, ends, ep, idx, nxt):
    out = {}
    for shift in range(-3, 4):
        j = np.clip(idx + shift, starts[ep], ends[ep]-1)
        out[f"shift_{shift:+}"] = compare(labels(c[j])[0], y)
    for threshold in [.90, .95, .98, 1.0]:
        out[f"scale_{threshold}_clipped"] = compare(
            np.clip(c[nxt]/threshold,0,1).astype("f4"), y)
    out["scale_0.95_unclipped"] = compare((c[nxt]/.95).astype("f4"), y)
    return out


def corners(k, pose):
    v = np.array([-60,60,60+30j,-60+30j,-15+30j,15+30j,15+120j,-15+120j])
    x, y, a = pose.astype(float).T
    predicted = (x+1j*y)[:,None] + np.exp(1j*a[:,None])*v
    check(np.stack([predicted.real,predicted.imag],axis=-1).astype("f4").reshape(N,16),
          k, "corners")
    delta = invert(k) - pose
    return dict(exact_float32_scalars=int(k.size),
                max_xy_euclidean=float(np.linalg.norm(delta[:,:2],axis=1).max()),
                max_abs_angle_rad=float(abs(delta[:,2]).max()))


def verify_raw_tree(path, tree):
    # Compare existing Git object IDs from the public HF API without fetching a second copy.
    import zipfile
    import hashlib
    with zipfile.ZipFile(path) as z:
        members = {n[6:] for n in z.namelist() if n.startswith("pusht/") and not n.endswith("/")}
        files = {f["path"]:f for f in tree if f["type"]=="file" and f["path"].startswith("pusht_cchi_v7_replay.zarr/")}
        if members != set(files):
            raise ValueError("unexpected Zarr tree")
        for key,f in files.items():
            d = z.read("pusht/"+key)
            check(hashlib.sha1(b"blob %d\0"%len(d)+d).hexdigest(), f["oid"], key)
    return len(files)

def pixels(archive, parquet, state):
    import io
    import zipfile
    import numcodecs
    import numpy as np
    import pyarrow.parquet as pq
    from PIL import Image
    images = pq.read_table(parquet, columns=['observation.image']).column(0)
    origin = state[:, 2].astype(float) + 1j * state[:, 3].astype(float)
    turn = np.exp(1j * state[:, 4].astype(float))
    prefix = 'pusht/pusht_cchi_v7_replay.zarr/data/img/'
    same = 0
    hits = []
    with zipfile.ZipFile(archive) as z:
        for start in range(0, len(state), 161):
            chunk = z.read(prefix + str(start // 161) + '.0.0.0')
            rgb = np.frombuffer(numcodecs.blosc.decompress(chunk), '<f4').reshape(161, 96, 96, 3)
            rgb = rgb[:len(state) - start]
            if not np.array_equal(rgb, rgb.astype('u1')):
                raise ValueError('non-byte image')
            rgb = rgb.astype('u1')
            for offset, frame in enumerate(rgb):
                data = images[start + offset].as_py()['bytes']
                with Image.open(io.BytesIO(data), formats=['PNG']) as img:
                    same += int(np.array_equal(np.asarray(img), frame))
            # Exact interior or outline greys. Antialiasing and rasterization make this approximate.
            mask = ((rgb == [143,163,184]).all(-1) | (rgb == [119,136,153]).all(-1))
            i, y, x = np.nonzero(mask)
            hit = []
            for c in (0,45j):
                rotation = turn[start + i]
                v = ((x + .5 + 1j*(y + .5))*(512/96) - origin[start+i] - c*(1-rotation))/rotation
                inside = (abs(v.real) <= np.where(v.imag <= 30,60,15)) & (v.imag >= 0) & (v.imag <= 120)
                hit.append(np.bincount(i,weights=inside,minlength=len(rgb))/np.bincount(i,minlength=len(rgb)))
            hits.append(np.stack(hit))
    a,b = np.concatenate(hits,axis=1)
    return dict(frames_rgb_identical=same, mean_fraction_of_gray_centers_inside=[float(a.mean()),float(b.mean())],
                direct_more=int(sum(a>b)), old_more=int(sum(a<b)), tied=int(sum(a==b)),
                target_7390=[float(a[7390]),float(b[7390])])


def video_control(root, ends):
    import subprocess
    import zipfile
    import numcodecs
    path = root/"pusht.mp4"
    version = subprocess.check_output(["ffmpeg","-version"],text=True).splitlines()[0]
    pts = subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
        "-show_entries","frame=pts_time","-of","json",str(path)])
    seconds = np.array([float(f["pts_time"]) for f in json.loads(pts)["frames"]])
    check(seconds,np.arange(N)/10,"video PTS")
    meta = pq.read_table(root/"pusht.episodes.parquet")
    for key, v in (("from_timestamp", np.r_[0,ends[:-1]]), ("to_timestamp", ends)):
        timestamps = np.array(meta["videos/observation.image/"+key])
        if not np.allclose(timestamps, v/10, rtol=0, atol=1e-9):
            raise ValueError("video time range")
    prefix = "pusht/pusht_cchi_v7_replay.zarr/data/img/"
    stats = []
    def mae(x,y):
        return np.abs(x.astype("i2")-y).mean(axis=(1,2,3))
    cmd = ["ffmpeg","-nostdin","-v","error","-threads","2","-i",str(path),
           "-map","0:v:0","-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","-"]
    with zipfile.ZipFile(root/"pusht.zip") as z, subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
        for i in range(0,N,161):
            buf = z.read(prefix+str(i//161)+".0.0.0")
            raw = np.frombuffer(numcodecs.blosc.decompress(buf),"<f4").reshape(161,96,96,3)[:N-i].astype("u1")
            video = np.frombuffer(proc.stdout.read(raw.size),"u1").reshape(raw.shape)
            if i:
                raw = np.concatenate([last_r,raw])
                video = np.concatenate([last_v,video])
            last_r,last_v = raw[-1:].copy(),video[-1:].copy()
            aligned = mae(video, raw)
            stats.append(np.stack([aligned[:-1],mae(video[:-1],raw[1:]),
                                   aligned[1:],mae(video[1:],raw[:-1])]))
        if proc.stdout.read(1) or proc.wait() != 0:
            raise ValueError("unexpected decoder output")
    pairs = np.concatenate(stats,axis=1)
    starts = np.r_[0,ends[:-1]]
    valid = np.ones(N-1,dtype=bool)
    valid[ends[:-1]-1] = False
    pairs[:,~valid] = 0
    by_episode = np.add.reduceat(pairs, starts, axis=1)
    return dict(version=version, pts_10hz_verified=len(seconds), verified_episode_ranges=len(ends),
                comparisons_per_direction=count(valid), rgb_mae_same_vs_next=(pairs[:2].sum(1)/valid.sum()).tolist(),
                rgb_mae_same_vs_previous=(pairs[2:].sum(1)/valid.sum()).tolist(),
                episodes_same_lower_than_next=count(by_episode[0]<by_episode[1]),
                episodes_same_lower_than_previous=count(by_episode[2]<by_episode[3]))


def run(root):
    receipt = json.loads(Path(__file__).with_name("evidence.json").read_text())
    inputs = receipt["inputs"]
    for name, info in inputs.items():
        check(digest(root/name), info["sha256"], name)
    for file,sha in zip(["pusht.zip","pusht.parquet","pusht_image.parquet","pusht_keypoints.parquet"],
                        [ZIP,VIDEO,IMAGE,KEYS]):
        check(inputs[file]["sha256"], sha, file)
    archive = root/"pusht.zip"
    state, act, ends = original(archive)
    ep, frame, nxt = boundaries(ends)
    idx = np.arange(N)
    starts = np.r_[0, ends[:-1]]
    valid = nxt != idx
    pose = state[:,2:]
    direct = coverage(pose)
    old = coverage(pose, old=True)
    curves = {"direct":direct, "position_first":old}
    score = {k:labels(c[nxt]) for k,c in curves.items()}
    result = dict(rows=N, episodes=len(ends), distinct_agent_action_pairs=len(
        np.unique(np.column_stack([state[:,:2],act]),axis=0)), observed_successors=count(valid),
        repeats=count(~valid), expected_next_done=count(nxt==ends[ep]-1),
        common_checks=["index","episode_index","frame_index","timestamp_10hz",
                       "observation.state","action","next.done"],
        all_common_checks_pass=True, files={}, controls={})
    result["versions"] = {k:packages.version(k) for k in
                          ["numpy","pyarrow","numcodecs","shapely","Pillow"]}
    result["versions"].update(python=platform.python_version(), GEOS=shapely.geos_version_string)
    for name in inputs:
        if not name.endswith(".parquet") or ".episodes." in name:
            continue
        ds = Path(name).stem
        keypoints = ds=="pusht_keypoints"
        t = rows(root/name, ["observation.environment_state"] if keypoints else [])
        validate(t, ends, state[:,:2], act)
        info = result["files"][name] = summary(t, starts)
        if "-" not in ds:
            info["episode_metadata_verified"] = metadata(root/(ds+".episodes.parquet"),starts,ends,t)
            check(np.array(pq.read_table(root/name, columns=["task_index"])["task_index"]),
                  np.zeros(N), "task_index")
        if keypoints:
            result["keypoints"] = corners(t["observation.environment_state"], pose)
        matches = []
        for k,(reward,success) in score.items():
            info[k] = compare(reward,t["next.reward"])
            info[k]["success_disagreements"] = count(t["next.success"] != success)
            if not info[k]["unequal"] and not info[k]["success_disagreements"]:
                matches.append(k)
        if len(matches)!=1:
            raise ValueError("no unique convention for "+name)
        info["match"] = matches[0]
        if ds in ["pusht","pusht_image"]:
            result["controls"][ds] = {k:controls(c,t["next.reward"],starts,ends,ep,idx,nxt)
                                      for k,c in curves.items()}
    a,b = (score[k][0] for k in curves)
    result["difference"] = dict(all=compare(a,b), observed_only=compare(a[valid],b[valid]),
        direct_higher=count(a>b), old_higher=count(b>a), equal_both_zero=count((a==0)&(b==0)),
        episodes_with_difference=count(np.logical_or.reduceat(a!=b, starts)),
        exactly_one_zero=count((a==0) != (b==0)),
        equal_nonzero=count((a==b) & (a>0)))
    result["coverage"] = {k:dict(maximum=float(c.max()), maximum_state=int(c.argmax()),
        episodes_max_next_coverage_ge_090=count(np.maximum.reduceat(c[nxt], starts) >= .90),
        above_095=np.flatnonzero(c>.95).tolist(), at_095=count(c==.95),
        closest_to_threshold=float(np.min(abs(c-.95)))) for k,c in curves.items()}
    # Compare changing the labels' time origin alone on equal interior support.
    inside = (idx >= starts[ep]+5) & (idx < ends[ep]-5)
    result["shift_image_labels_vs_pusht"] = dict(
        interior_rows=count(inside), offsets={
            str(h): compare(a[inside], b[idx[inside]+h]) for h in range(-5,6)})
    result["cases"] = {str(i):dict(episode=int(ep[i]), frame=int(frame[i]),
        target=int(nxt[i]), next_done=bool(nxt[i]==ends[ep[i]]-1),
        direct_coverage=float(direct[nxt[i]]), old_coverage=float(old[nxt[i]]),
        direct_reward=float(a[i]), old_reward=float(b[i])) for i in
        [7389,int(a.argmax()),int(np.argmax(abs(a-b))),159,160]}
    result["video"] = video_control(root,ends)
    result["pixels"] = pixels(archive, root/"pusht_image.parquet", state)
    if (root/"raw_tree.json").exists():
        result["mirror_zarr_members_matching_git_oid"] = verify_raw_tree(
            archive, json.loads((root/"raw_tree.json").read_text()))
    return result


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, allow_nan=False))
