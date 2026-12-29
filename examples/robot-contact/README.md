# Which button did the loaded frame show?

Keep the edit map before handing off a conversion. Then check the two samples your reader actually returns.

For this reversed pack of [two simulated inspections](https://huggingface.co/datasets/epistemedeus/quiet-fault/tree/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10), use these zero-based rows for review. The clock starts at 200 ms.

| Delivered slot | Video time | Source | Action index | Button decision |
| ---: | ---: | --- | ---: | --- |
| 8 | 520 ms | e01 f242 | 9719 | Square, all-clear. It missed the fault. |
| 19 | 960 ms | e00 f323 | 12959 | Nearest round, reject slot 0. Correct. |

Both samples passed lossless regrouping and the agreed CRF 18 conversion. Swapping the two clips kept all 22 timestamps and reversed both answers. At CRF 27, replacing f323 with f322 produced **the same MP4 bytes**. Keep e01. For e00, use the pinned original or get an independent trace from before encoding.

Look once at each loaded view to confirm the dark tip and the button shape remain visible. Seeing the right button alone missed seven wrong frame/action pairs in these tests. This checks two review samples. All signals are simulated.

## Replay without an account

Put replay.py, evidence.json and rows.csv together. On Ubuntu with Python 3.12, pip, curl and taskset, choose an allowed CPU in place of 0 if needed.

```sh
mkdir tmp
export TMPDIR="$PWD/tmp" PIP_CONFIG_FILE=/dev/null
taskset -c 0 python3 -m venv --without-pip .venv
taskset -c 0 python3 -m pip --isolated --disable-pip-version-check --cache-dir "$PWD/cache" --python .venv install --only-binary=:all: av==15.1.0 numpy==2.2.6 h5py==3.13.0
taskset -c 0 .venv/bin/python replay.py --fetch > run.json
cmp evidence.json run.json
taskset -c 0 .venv/bin/python replay.py --rows > run.csv
cmp rows.csv run.csv
taskset -c 0 .venv/bin/python replay.py > offline.json
cmp evidence.json offline.json
```

The first run fetches 963,527 bytes of [MIT inputs](https://huggingface.co/datasets/epistemedeus/quiet-fault/blob/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10/LICENSE) after setup. Subsequent runs are offline. Existing files stay untouched. Success includes deliberate faults. A changed input stops the replay with exit 2. Inspect it and use a fresh directory with `--root clean --fetch`. Exact comparisons depend on the recorded software versions.

[Check a separate repack, see the controls and read the limits](review.md) · [Per-window results](rows.csv) · [Evidence](evidence.json)
