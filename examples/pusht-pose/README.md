# Recover the missing T pose in PushT

LeRobot’s `observation.state` gives the pusher’s x and y. To recover the T block’s x, y and angle, use [recover.py](recover.py) with either the original archive or the smaller keypoint file. **You can keep the data you already train on.** The script writes a separate CSV keyed by the original row index and leaves both inputs untouched.

## Get the pose without the video

Use Python 3.12. Save the linked files under the names below, next to the script. For one run you need one target and one source.

| Choose | Save as | What it gives you |
| --- | --- | --- |
| Target | [pusht.parquet](https://huggingface.co/datasets/lerobot/pusht/resolve/7628202a2180972f291ba1bc6723834921e72c19/data/chunk-000/file-000.parquet) | 674 KB of rows for the video dataset |
| Alternative target | [pusht_image.parquet](https://huggingface.co/datasets/lerobot/pusht_image/resolve/1b84c4882e2ab57ccfa3135e4becec6448a32f22/data/chunk-000/file-000.parquet) | The image dataset, with embedded PNGs |
| Source | [pusht_keypoints.parquet](https://huggingface.co/datasets/lerobot/pusht_keypoints/resolve/ace8c161a68bc025c21a5f29f85b86a9a2c5e64b/data/chunk-000/file-000.parquet) | 1.98 MB, approximate pose from the first two corners |
| Alternative source | [pusht.zip](https://diffusion-policy.cs.columbia.edu/data/training/pusht.zip) | Original float32 pose, read directly from the ZIP |

For the smallest pair, run

```sh
python -m pip install numpy==2.2.6 pyarrow==27.0.0
python recover.py pusht.parquet pusht_keypoints.parquet -o approximate.csv
```

For the exact pose and an independent calculation of the reward, run

```sh
python -m pip install numpy==2.2.6 pyarrow==27.0.0 numcodecs==0.18.0 shapely==2.2.0
python recover.py pusht_image.parquet pusht.zip -o exact.csv
```

Change the first filename to work with the other target. Omit `-o` for a read-only check. The script requires the exact file hashes in [evidence.json](evidence.json) and refuses to overwrite an existing CSV. Use a fresh output name. It checks row, episode, frame, time, pusher state, action and done flags before writing.

**Expected output** covers 25,650 rows across 206 episodes. Exactly 25,444 rows have a recorded successor. Look up the block at the current row in `block_x`, `block_y` and `block_angle_rad`. The three columns describing the next row are empty at each episode end. Poses alone cannot restore velocities or the result of a final unrecorded step.

## How the join works

In the ZIP, open `pusht/pusht_cchi_v7_replay.zarr`. Given exclusive ends from `meta/episode_ends`, episode `e` starts at zero for the first episode and `ends[e-1]` thereafter. Check that the zero-based frame is within that episode. The block pose is `data/state[start + frame, 2:5]`. The [historical converter](https://github.com/huggingface/lerobot/blob/a4d77b99f0d731a5e82b0feab7eb8341de475fb3/lerobot/common/datasets/push_dataset_to_hub/pusht_zarr_format.py#L75-L198) uses the pose to score transitions and saves the pusher coordinates.

For the LeRobot keypoints, the midpoint of [corners 0 and 1](https://github.com/huggingface/gym-pusht/blob/291cca77e8cca3f148628e3420f308609904a1c4/gym_pusht/envs/pusht.py#L520-L541) gives the origin. Their direction gives the angle modulo 2π. The largest errors against the archive were 0.00001526 world units and 0.000000335 radians. This route copies the keypoint file’s verified labels. The raw archive’s nine keypoints use a different convention.

## Why the reward source matters

On these revisions the two targets agree on all pusher states and actions. They disagree on 21,726 stored rewards. The order even reverses for these two transitions.

| Label index | Pose index used for scoring | Video reward | Image reward |
| ---: | ---: | ---: | ---: |
| 7,389 | 7,390 | 0.312440 | 1.000000 |
| 4,122 | 4,123 | 0.948880 | 0.266631 |

For overlap at the recorded pose, use the direct reward in the CSV. To reproduce an older experiment, keep its dataset revision and scoring convention. The video and keypoint labels match the block at its recorded position and angle. The image labels match the earlier position-first convention. [Gym PushT’s fix](https://github.com/huggingface/gym-pusht/pull/13) explains why those differ. With local center of gravity `c = (0, 45)`, applying rotation R after setting position moves the origin by `c − Rc`. Both conventions reproduce their respective reward and success columns exactly at float32 precision. This identifies the numeric convention. The exact historical software build remains unknown.

The converter scores the next pose within each episode and repeats the last pose at the boundary. Both final rows per episode have `next.done` set, so use episode bounds to split the data. Among transitions with an observed successor, 21,520 rewards differ. The only stored image success is at index 7,389. Neither file measures the success rate of a new policy.

## Reproduce the comparison

[The evidence file](evidence.json) lists source URLs, digests, versions and results. Save the four files in the table inside `inputs/` and run `python test_recover.py inputs` with the exact-pose dependencies. This independently scores both targets by clipping rectangles and checks all four CSV combinations, wrong inputs and an attempted overwrite.

For the historical and pixel checks, save all files listed under `inputs` in the JSON using its filenames. Install Pillow 13.0.0 and put FFmpeg and ffprobe on PATH. Run `python audit.py inputs`. Compare with `measurements` in the JSON. Include the optional `raw_tree.json` only for the mirror check. Decoder versions can affect pixel differences.

The scripts run locally. The original datasets remain with their publishers under their own terms.
