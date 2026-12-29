"""Run python test_recover.py INPUT_DIR after audit.py. Local temporary CSVs only."""
import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

import recover as r


def clip(poly, axis, limit, sign):
    result = []
    for a, b in zip(poly, poly[1:] + poly[:1]):
        u = sign * (a[axis] - limit)
        v = sign * (b[axis] - limit)
        if u >= 0:
            result.append(a)
        if (u >= 0) != (v >= 0):
            t = u / (u - v)
            result.append((a[0] + t*(b[0]-a[0]), a[1] + t*(b[1]-a[1])))
    return result


def independent(x, y, theta, legacy):
    # Two rectangles in goal coordinates. Clip each to each goal rectangle.
    # No polygon library, Pymunk or converter. Area by the shoelace formula.
    x, y, theta = float(x)-256, float(y)-256, float(theta)
    if legacy:
        x += 45 * math.sin(theta)
        y += 45 * (1 - math.cos(theta))
    x, y = (x+y)/math.sqrt(2), (y-x)/math.sqrt(2)
    c, s = math.cos(theta-math.pi/4), math.sin(theta-math.pi/4)
    rects = [(60,0,30), (15,30,120)]
    area = 0
    for w, lo, hi in rects:
        corners = [(x+c*i-s*j, y+s*i+c*j) for i,j in [(-w,lo),(w,lo),(w,hi),(-w,hi)]]
        for width, bottom, top in rects:
            poly = clip(clip(corners,0,-width,1),0,width,-1)
            poly = clip(clip(poly,1,bottom,1),1,top,-1)
            area += .5 * abs(sum(a*d-b*c1 for (a,b),(c1,d) in zip(poly,poly[1:]+poly[:1])))
    return area / 6300


def run(root):
    video, image, keys, archive = [root/name for name in
        ("pusht.parquet","pusht_image.parquet","pusht_keypoints.parquet","pusht.zip")]
    for path, sha in zip([video,image,keys,archive],[r.VIDEO,r.IMAGE,r.KEYS,r.ZIP]):
        r.check(r.digest(path),sha,path.name)
    state, act, ends = r.original(archive)
    ep, frame, nxt = r.boundaries(ends)
    observed = nxt != np.arange(r.N)
    result = {}
    for target, legacy in [(video, False), (image, True)]:
        t = r.rows(target)
        cov = np.array([independent(*pose, legacy) for pose in state[:,2:]])
        y = np.minimum(1., cov[nxt]/.95).astype("f4")
        r.check(y,t["next.reward"],"independent scores")
        r.check(cov[nxt]>.95,t["next.success"],"independent success")
        result[target.name] = dict(rectangle_clip_exact_rows=len(y))
    reference = r.rows(video)
    with tempfile.TemporaryDirectory() as temp:
        for target in (image,video):
            for source in (archive,keys):
                dest = Path(temp)/(target.name+source.name+".csv")
                cmd = [sys.executable, str(Path(r.__file__)),str(target),str(source),"-o",str(dest)]
                subprocess.run(cmd,check=True,stdout=subprocess.PIPE)
                with dest.open() as f:
                    table = list(csv.reader(f))[1:]
                r.check(len(table),r.N,"row count")
                r.check(np.array([line[:3] for line in table],int),
                        np.column_stack([np.arange(r.N),ep,frame]),"keys")
                pose = np.asarray([line[3:6] for line in table],float)
                error = np.max(np.abs(pose-state[:,2:]),axis=0)
                limit = np.array([2e-5,2e-5,4e-7]) if source==keys else np.zeros(3)
                if not np.all(error <= limit):
                    raise ValueError("pose error")
                for i in range(r.N):
                    if not observed[i]:
                        r.check(table[i][-3:],[""]*3,"tail")
                    else:
                        r.check(np.asarray(table[i][-3:],float),
                                [i+1,reference["next.reward"][i],0],"observed label")
                result[target.name][source.name] = dict(csv_rows=len(table),blank_tails=len(ends),
                                                        max_abs_error_x_y_angle_rad=error.tolist())
        before = r.digest(dest)
        proc = subprocess.run(cmd,capture_output=True)
        if proc.returncode == 0 or b"FileExistsError" not in proc.stderr:
            raise ValueError("overwrite not blocked")
        r.check(r.digest(dest), before, "unchanged output")
        bad = Path(temp)/"bad"
        bad.write_bytes(b"wrong input")
        try:
            r.join(bad, archive)
        except ValueError as exc:
            if "revision" not in str(exc):
                raise
        else:
            raise ValueError("incorrect pin accepted")
    y, success = r.labels(np.array([0., .95, .96]))
    r.check(y,[0,1,1],"synthetic clipping")
    r.check(success,[False,False,True],"synthetic strict threshold")
    result["synthetic_threshold_and_clip"] = "pass"
    rejected = []
    for field in r.FIELDS[:7]:
        t = reference.copy()
        t[field] = t[field].copy()
        t[field][160] = t[field][160] + 1 if field != "next.done" else False
        try:
            r.validate(t,ends,state[:,:2],act)
        except ValueError as exc:
            if field not in str(exc):
                raise
            rejected.append(field)
        else:
            raise ValueError("accepted corruption in "+field)
    result["refused"] = rejected + ["unknown file digest","overwrite"]
    return result


if __name__=="__main__":
    print(json.dumps(run(Path(sys.argv[1])),indent=2))
