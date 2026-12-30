# Count contact before filtering poses in AXIS-Bench

**A two-frame shift changes whether frame 93 gets sampled.** For the released rule, count three consecutive render rows. The [reach example](https://github.com/axis-bench/axis-bench/blob/c4ac736a09e6d910639395fffcd7f7d5aa64c518/experiments/examples/relabel.py#L28-L47) uses distance and has no contact transition. For approach-aware scoring, [the phase function](https://github.com/axis-bench/axis-bench/blob/c4ac736a09e6d910639395fffcd7f7d5aa64c518/axis_qvla/labels/phase.py#L29-L46) takes the first row of a stable run of `contact_target_finger OR contact_target_eef`, subject to its edge and approach rules.

In [task 880, attempt 814253](https://huggingface.co/datasets/axisrobotics/qvla-v1-corpus/tree/v1.0/traces_sample/corpus/task_880), episode 0 has 68 recorded states at 5 Hz and 204 rows at 15 fps. The first stable target finger run begins with rows **96, 97, 98**. Only 98 is a pose anchor. Requiring three positive anchors instead gives **98, 101, 104**.

| Decision for zero-based frame 93 | Released rule | Three anchors |
|---|---:|---:|
| Phase boundary | 96 | 98 |
| Last row read by the approach window | 95 | 97 |
| Weight | 1 | 2 |
| Global top half | Drop | Keep |
| Separate quality tag | 1 | 5 |

The [window code](https://github.com/axis-bench/axis-bench/blob/c4ac736a09e6d910639395fffcd7f7d5aa64c518/axis_qvla/signals/methods/awr_chunk.py#L107-L134) requires an end minus start of at least 3. A span of 2 gives zero advantage. A span of 4 reaches the weight cap here. Both windows have valid endpoints. Frame 94 flips too. Frame 95 stays dropped. On task 815, attempt 1004160, both boundaries are 98 and every weight agrees.

Keep the full episode in frame order. Use `is_anchor` for pose provenance and `reward_valid` for reward coverage. Read the published geometric contact flags from Parquet. A scene-free relabel emits none. These flags cannot establish physical contact timing.

[Compare frames 93, 94 and 95](expected.json) with a reader of your own. The check reproduced all 1,318,720 entries in the released top-half schedule and all 1,906,469 tag entries. It then changed one episode’s onset with the released scales fixed. Filtering and tagging are separate methods. This measures how the input changes the labels. Policy performance was outside the experiment.

## Reproduce

Use a fresh Python 3.12 environment on Linux with authenticated `gh`, `curl` and [check.py](check.py). Fetch stages the pinned source files and 20.6 MiB of data and labels. The final command works offline.

```sh
python3 -m pip install numpy==1.26.4 scipy==1.17.1 pandas==3.0.3 pyarrow==25.0.0
python3 -B check.py --fetch
python3 -B check.py > result.json
```

Derived comparison of [Axis Robotics and community contributors' qvla-v1-corpus v1.0](https://huggingface.co/datasets/axisrobotics/qvla-v1-corpus/tree/v1.0/traces_sample), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [AXIS-Bench code at c4ac736](https://github.com/axis-bench/axis-bench/blob/c4ac736a09e6d910639395fffcd7f7d5aa64c518/LICENSE) is Apache-2.0.
