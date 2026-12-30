# Which 9 came from a new reading?

Three ROS 2 MCAP files produced **five byte-identical LeRobot v3 files per export** with Forge. Each run shows `[7, 9, 9, 9, 11]` at 50 Hz. The state statistics count five rows. Which of the repeated values did the sensor record again?

| Recording | Logged sensor times in ms | First tick at 1000 ms | Reused reading |
| --- | --- | --- | --- |
| A | 995, 1015, 1035, 1075 | 5 ms old | Frame 3 at 1060 ms |
| B | 1005, 1015, 1035, 1075 | First log is 5 ms later | Frame 3 at 1060 ms |
| C | 995, 1015, 1045, 1075 | 5 ms old | Frame 2 at 1040 ms |

Frames start at zero. **At 1040 ms, A has a new 9 and C still uses the one from 1015.** In C even switching to nearest picks a different record and leaves the export unchanged. The startup case in B is a separate decision. [Forge fills from the first reading](https://github.com/arpitg1304/forge/blob/72b3a5c7b7ea5149367d36c0748bcacc2d967eec/forge/formats/mcap/sync.py#L53-L69) when nothing has been logged yet. A and B both pass a 50 ms tolerance because both absolute differences equal 5 ms.

## Check the selection before dropping the source

We built this example for the [LeRobot discussion on reused measurements](https://github.com/huggingface/lerobot/issues/4368#issuecomment-7908623945). Save the original tick, feature, clock, selection rule and selected record ID before conversion. Check strict hold on the same clock with unique times and no stale samples.

```python
want = max((s for s in logs if s <= tick), default=None)
assert (selected if valid else None) == want
```

[This reader](https://github.com/arpitg1304/forge/blob/72b3a5c7b7ea5149367d36c0748bcacc2d967eec/forge/formats/mcap/decoders.py#L95-L104) uses MCAP log time. The synthetic header and publication times stayed fixed. Subscriber arrival is unknown. To detect reuse, compare consecutive valid record IDs. To keep the full grid, mark unsupported startup values invalid for strict hold. A nearest or interpolated sample can legitimately use a later record. Test each rule separately.

## Reproduce

Run beside [hold.py](hold.py) with Bash, GNU tar, gh, Python 3.12 and pip 24. No ROS required. This exercises Forge's MCAP reader, its v3 writer and reader, and PyArrow. The upstream `LeRobotDataset.create`, merge and normalization checks remain separate.

```bash
set -eo pipefail
pin=72b3a5c7b7ea5149367d36c0748bcacc2d967eec
d=$(mktemp -d ./hold.XXXXXXXX)
gh api "repos/arpitg1304/forge/tarball/$pin" |
  tar -xz -C "$d" --strip-components=1 --wildcards '*/forge/*'
python3 -m venv --without-pip "$d/venv"
python3 -m pip --python "$d/venv" --isolated install --only-binary=:all: \
  numpy==2.2.6 PyYAML==6.0.2 typer==0.16.0 rich==14.0.0 fsspec==2025.5.1 \
  mcap==1.3.0 mcap-ros2-support==0.5.5 pandas==2.2.3 pyarrow==21.0.0
PYTHONPATH="$d" OPENBLAS_NUM_THREADS=1 "$d/venv/bin/python" hold.py
```

A second read maps synthetic velocity tags to record IDs. The test derives `age_ms` (tick minus selected log time), validity and reuse from that read. Those diagnostics come from the test alone.

```text
A age_ms [5, 5, 5, 25, 5] valid [1, 1, 1, 1, 1] reuse [3]
B age_ms [-5, 5, 5, 25, 5] valid [0, 1, 1, 1, 1] reuse [3]
C age_ms [5, 5, 25, 15, 5] valid [1, 1, 1, 1, 1] reuse [2]
C tick_ms=1040 hold_ms=1015 nearest_ms=1045 value=9
identical_v3_files=5 state=[7, 9, 9, 9, 11] equal_neighbors=[2, 3]
```
