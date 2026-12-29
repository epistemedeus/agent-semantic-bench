# Which camera frames belong with these actions?

Two episodes contain the same number of frames. Swap their video windows and every timestamp still passes. **Which check catches it?**

| Check | Swapped frames detected | False alarms on original frames |
| --- | ---: | ---: |
| Frame count and local time | 0 | 0 |
| Blue pusher more than 5 pixels from recorded state | 16,160 | 0 |
| Frame order against the recorded source layout | 16,798 | 0 |
| Decoded pixels against a trusted copy | 16,798 | 0 |

The test exchanged 69 pairs of equal-length episodes in memory. It used 16,798 frames from [simulated PushT at a fixed revision](https://huggingface.co/datasets/lerobot/pusht/tree/7628202a2180972f291ba1bc6723834921e72c19). The original files passed. Reversing the swaps cleared every flag.

**Check the source layout first.** This recording stores video in the same order as the action rows. If your pipeline rearranges the video, compare against the agreed map of episode IDs and frame ranges instead. The blue pusher check missed 638 frames. In one of those, the object in the wrong image was just 0.10 pixels from the expected position.

[See the closest miss and method](review.md) · [Inspect the per-episode counts](evidence.json) · [Download the reader](holdout.py)

[Recover the T block’s pose](../pusht-pose/README.md) when the pusher and camera agree but the reward looks wrong. Two PushT datasets share every action and disagree on 21,726 rewards.

## Try this on a delivery

Ask for the source episode ID, camera file and start and end frame for each segment. Keep one trusted copy of that mapping before conversion. Trace a single episode from the delivered rows back to the frames the training reader actually returns.

For **300 USD**, SameDayDesk can compare one agreed sample before and after conversion and return the first mismatch, if any, with a check you can rerun. [Describe your recording format and acceptance rule](mailto:contact@neomorphic.io?subject=Robot%20camera%20comparison). Start with the format and the decision you need to make.

## Run it

Save [holdout.py](holdout.py) and [evidence.json](evidence.json) in a new directory and open it in a terminal. Use Ubuntu with Python 3.12, pip 24, curl and taskset. No account, model, Node or separate video installation is needed. The first command group installs three pinned Python packages. The second downloads about 7.7 MB of public data into sample on request. No data is uploaded.

```sh
mkdir tmp
export TMPDIR="$PWD/tmp" PIP_CONFIG_FILE=/dev/null
taskset -c 0 python3 -m venv --without-pip .venv
taskset -c 0 python3 -m pip --isolated --disable-pip-version-check --cache-dir "$PWD/cache" --python .venv install --only-binary=:all: numpy==2.2.6 pyarrow==21.0.0 av==15.1.0
```

```sh
taskset -c 0 .venv/bin/python holdout.py --fetch > run.json
cmp evidence.json run.json
taskset -c 0 .venv/bin/python holdout.py > offline.json
cmp evidence.json offline.json
```

These commands use CPU 0. If your host restricts CPUs, substitute one allowed CPU. Each successful cmp is silent and exits 0. A successful reader exit means the experiment ran, including the deliberate faults. A missing or changed input stops the evaluation with exit 2. Inspect the named file before moving it aside and fetching again. Existing files are never overwritten by the reader.

## Read the result

Open [review.md](review.md) for the decision and the closest miss. For the counts alone, run this after the first replay.

```sh
.venv/bin/python -c 'import json; print(json.dumps(json.load(open("run.json"))["results"]["swapped"]["flagged"], indent=2))'
```

In evidence.json, selection lists every pair and unused episode. Each result counts flags among the same 16,798 frames and 138 episodes. The blue_by_episode rows give the target, donor, length and three flag counts in original, swapped and restored order. All indices start at zero. The files section gives byte lengths and SHA-256 hashes. Append each path to base for its exact public URL.

## What ran

The commands above were exercised on Ubuntu with Python 3.12.3 and pip 24.0. The first setup populated the local wheel cache. A second empty environment used the same setup with the cache directory set to "$PWD/../cache". To avoid downloading the video twice, the first acquisition used curl for meta/info.json and the script's prepare function with fetching enabled for both Parquet files and the MP4. The fresh command line replay reused those three checked files and fetched the missing info file. Both command line runs matched evidence.json byte for byte. An empty offline directory and a same-size edit to info.json with --fetch both stopped with exit 2.

The reader streams RGB frames with PyAV. It retains row data, per-frame hashes and measurements only. It targets this fixed single-camera layout. For a different delivery, establish its own trusted mapping before using the decision rule.
