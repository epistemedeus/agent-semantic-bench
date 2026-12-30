"""Five clock ticks, three ROS 2 MCAPs. Run with Forge 72b3a5c7 and assertions on."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq
from mcap_ros2.writer import Writer

from forge.formats.lerobot_v3 import LeRobotV3Reader, LeRobotV3Writer, LeRobotV3WriterConfig
from forge.formats.mcap import MCAPReader, TopicConfig, validate_config
from forge.formats.mcap.topic_config import FieldMapping, SyncPolicy

MS = 1_000_000  # ns
TICKS = [1000, 1020, 1040, 1060, 1080]  # integer ms on the bag clock
HEADERS = [990, 1010, 1030, 1070]
VALUES = [7, 9, 9, 11]
CASES = {  # log times, expected selected record ordinals
    "A": ([995, 1015, 1035, 1075], [0, 1, 2, 2, 3]),
    "B": ([1005, 1015, 1035, 1075], [0, 1, 2, 2, 3]),
    "C": ([995, 1015, 1045, 1075], [0, 1, 1, 2, 3]),
}
JOINT = """std_msgs/Header header
string[] name
float64[] position
float64[] velocity
float64[] effort
================================================================================
MSG: std_msgs/Header
builtin_interfaces/Time stamp
string frame_id
================================================================================
MSG: builtin_interfaces/Time
int32 sec
uint32 nanosec
"""


def write_bag(path, logs):
    # Synthetic clock in the action slot. Only the second stream is under test.
    rows = [(t, "/tick", t, i, i) for i, t in enumerate(TICKS)]
    rows += [(t, "/sensor", HEADERS[i], VALUES[i], i) for i, t in enumerate(logs)]
    with path.open("wb") as stream, Writer(stream) as writer:
        schema = writer.register_msgdef("sensor_msgs/msg/JointState", JOINT)
        for log, topic, header, value, i in sorted(rows):
            stamp = dict(sec=header // 1000, nanosec=header % 1000 * MS)
            # Velocity is an ordinal tag for a separate diagnostic read only.
            msg = dict(
                header=dict(stamp=stamp, frame_id="test"), name=["x"],
                position=[float(value)], velocity=[float(i)], effort=[],
            )
            publish = header + 2 if topic == "/sensor" else log
            writer.write_message(
                topic, schema, msg, log_time=log * MS, publish_time=publish * MS, sequence=i
            )


def read_bag(path, field, method="hold"):
    config = TopicConfig(
        fields={
            "action": FieldMapping("/tick", "position"),
            "observation.state": FieldMapping("/sensor", field),
        },
        sync=SyncPolicy(primary="action", method=method, max_skew_ms=50),
    )
    validate_config(config)
    (episode,) = MCAPReader().read_episodes(path, config)
    return episode


def frames(episode):
    rows = list(episode.frames())
    assert all(not f.extras for f in rows)
    assert [f.index for f in rows] == list(range(5))
    assert [f.action.item() for f in rows] == list(range(5))
    assert all(abs(f.timestamp * 1000 - t) < 0.001 for f, t in zip(rows, TICKS))
    return [f.state.item() for f in rows]


def export(bag, output, method):
    episode = read_bag(bag, "position", method)
    states = frames(episode)
    cfg = LeRobotV3WriterConfig(fps=50, task="Sample a synthetic signal")
    LeRobotV3Writer(cfg).write_dataset(iter([episode]), output)
    (replay,) = LeRobotV3Reader().read_episodes(output)
    assert frames(replay) == states
    table = pq.read_table(output / "data")
    assert set(table.column_names) == {
        "episode_index", "frame_index", "index", "timestamp", "task_index",
        "observation.state", "action",
    }
    assert table["observation.state"].to_pylist() == [[x] for x in states]
    stats = json.loads((output / "meta/stats.json").read_text())
    assert stats["observation.state"]["count"] == [5]

    files = {p.relative_to(output): p.read_bytes() for p in output.rglob("*") if p.is_file()}
    return states, files


def matches_hold(logs, tick, selected, valid):
    """Strict hold on this clock, with unique times and no staleness cutoff."""
    want = max((s for s in logs if s <= tick), default=None)
    return (selected if valid else None) == want


def convert(root, name, logs, expected_ids):
    bag = root / (name + ".mcap")
    write_bag(bag, logs)
    states, files = export(bag, root / name, "hold")
    assert states == [7, 9, 9, 9, 11]
    # Recover the selected IDs independently of equal positions. Never export this pass.
    ids = frames(read_bag(bag, "velocity"))
    assert ids == expected_ids
    selected = [logs[int(i)] for i in ids]
    age = [t - s for t, s in zip(TICKS, selected)]
    assert max(map(abs, age)) <= 50  # naive skew check passes even for B
    valid = [a >= 0 for a in age]
    # Strict hold masks startup and uses the latest eligible record thereafter.
    # We derive these bits from tags. Forge does not emit them.
    for t, s, ok in zip(TICKS, selected, valid, strict=True):
        assert matches_hold(logs, t, s, ok), (name, t, s, ok)
    if name == "B":
        assert age[0] == -5 and not matches_hold(logs, TICKS[0], selected[0], True)
    repeats = [i for i in range(1, 5) if ids[i] == ids[i - 1]]
    naive = [i for i in range(1, 5) if states[i] == states[i - 1]]
    assert naive == [2, 3] and naive != repeats
    print(name, "age_ms", age, "valid", list(map(int, valid)), "reuse", repeats)
    if name == "C":
        # A real policy swap hides behind equal positions at tick 1040.
        nearest = export(bag, root / "nearest", "nearest")
        assert nearest == (states, files)
        near = frames(read_bag(bag, "velocity", "nearest"))
        future = logs[int(near[2])]
        assert (selected[2], future) == (1015, 1045)
        # Masking the future reading still misses an available older one.
        assert not matches_hold(logs, TICKS[2], future, True)
        assert not matches_hold(logs, TICKS[2], future, False)
        print(f"C tick_ms={TICKS[2]} hold_ms={selected[2]} "
              f"nearest_ms={future} value={states[2]:g}")
    return files, list(map(int, states)), naive


def test_hold():
    if not __debug__:
        raise SystemExit("Enable assertions (run without -O).")
    with TemporaryDirectory() as tmp:
        a, b, c = [convert(Path(tmp), k, *v) for k, v in CASES.items()]
        assert a == b == c
        files, states, naive = a
        assert len(files) == 5
        print(f"identical_v3_files={len(files)} state={states} equal_neighbors={naive}")


if __name__ == "__main__":
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    test_hold()
