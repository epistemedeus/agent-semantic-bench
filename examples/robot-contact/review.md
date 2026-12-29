# Can I use this frame to review the button decision?

**Use both rows below for the lossless and agreed CRF 18 packs. At CRF 27, use only e01 for an exact frame/action review.** In that encode, replacing e00 f323 with f322 before compression produced the identical file. Neither a second viewer nor a closer look can recover the missing distinction. For e00, go back to the verified source or require independent evidence of the encoder input.

## Two rows to request

These are the **deepest sampled presses** after initial button contact, while contact still holds. The clip order is e01 then e00. All indices start at zero. Times are in ms.

| Source and source PTS | Delivered slot | Actual PTS × 1/12800 s | Delivered ms | Action row | Step start → pose clock | Recorded decision |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| e01 f242 at 9680 | 8 | 6656 | 520 | 9719 | 10919 → 10920 | Square 3, all-clear, failure |
| e00 f323 at 12920 | 19 | 12288 | 960 | 12959 | 14159 → 14160 | Round 0, reject 0, success |

Both trials have target 0 on simulated fixture 46000. Keep e01 as an example of a mistaken clearance. A training label for what should have happened would be 0 in both cases.

The [source map](https://huggingface.co/datasets/epistemedeus/quiet-fault/blob/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10/frames.json) puts video PTS at the beginning of each 40 ms block. Its pose follows action `min(40*f+39, N-1)`. HDF5 time starts at 1200 ms, and the pose clock advances another millisecond after the command. The source videos contain 339 and 258 frames with final durations 27 and 17 ms respectively for e00 and e01. All 597 decoded timestamps and durations passed. The replay checks the pin and the map's four data hashes, including the CSV and HDF5 hashes carried forward from the map's earlier source revision.

| Episode | Contact action range from map | First crossing action | Post-step ms | First sampled below threshold | First frame after contact ends |
| --- | --- | ---: | ---: | ---: | --- |
| e00 | 12713 to 12997 | 12724 | 13925 | 318 | 324, action 12999 |
| e01 | 9463 to 9747 | 9474 | 10675 | 236 | 243, action 9759 |

The final column has zero recorded tip load. Both selected rows have 4.47048664 N simulated pre-integration load. Each selected command equals the previous frame's command exactly. The actual three-component values are in [evidence.json](evidence.json) under `episodes`. A command vector or load alone cannot pick the right row.

The replay derives the singleton pressed button from HDF5 contact flags and minimum slide below −0.003 m, checks crossing clocks and reads the indexed command. It cross-checks the label and outcome with [episodes.csv](https://huggingface.co/datasets/epistemedeus/quiet-fault/blob/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10/episodes.csv) and the map. The exact deepest-frame designation comes from that pinned map. The HDF5 observations lack a full per-tick button trajectory for recomputing the minimum's sampled index. No simulation or embedded source ran.

## What a receiver can decide

1. **Camera.** Keep an independent edit list. Old order puts e00 frames 315 through 325 first, then e01 frames 234 through 244. New order reverses those two 440 ms cuts. Both use one 960 × 540 H.264 file starting at 200 ms. Check the absolute PTS grid, durations and all 11 decoded YUV420P frames of each cut. For lossless, bind directly to the source planes. For a known lossy recipe, convert the originals independently in the approved order and compare decoded outputs. Also test the opposite order and substitute each immediate neighbor at the target slot. Hold a target if a neighbor produces the same image or its reference image appears at multiple slots.
2. **Sample.** Preserve the delivery's claims. Reopen the file with PyAV, seek using the declared window's slot + 8 and read the returned PTS, pixels and selected HDF5 row. Compare them to the independent plan. A stale receiver plan can cause a conflict too. Resolve which edit was approved before changing either side. Keep a missing map unresolved.
3. **Review task.** Look at the two actual loaded views once per new transform. Is the dark tip over the nearest round button or the far square? Both were visible in the inspected CRF 18 samples. A top 220-row crop removed both buttons despite correct reads. The replay uses the lower mean red channel in two 10 × 10 patches centered at (534,451) and (710,284) as a simple cue for this fixed pair. The spots were chosen on the source images. Even e01 f243 after release gives the expected binary cue. Use the cue only to check this view. It cannot establish contact, timing, identity, or fitness for another task.

## Results

Each of 23 controlled deliveries or reader configurations requests the same two rows. Physical donors are recorded when making each test, withheld from the checker and joined afterward to score its output. A correct pair means the intended donor frame and action index, independent of claim, view or clock defects.

| Evidence taken alone | Correct pairs among passes | Wrong pairs among passes | Missing reads among passes |
| --- | ---: | ---: | ---: |
| 22 frames, 40 ms cadence, 880 ms duration | 31 | 13 | 2 |
| Claim agrees with receiver plan | 24 | 10 | 0 |
| Camera window bound | 20 | 4 | 2 |
| Requested slot, clock, reference pixels and command row agree | 21 | 1 | 0 |
| Button cue agrees | 29 | 7 | 0 |
| All checks, including visible full view | 17 | 0 | 0 |

The rule cleared 17 of 31 correct pairs and withheld all 13 incorrect pairs. It withheld 29 requests, including 14 correct pairs. Those 14 comprise five map conflicts, two missing receiver plans, two clock errors, two cropped views, two unconfirmed encodes and one ambiguous target. Button reads alone were 36 correct, six wrong and four unavailable. These repeated interventions on two examples give no population error estimate.

| Control | Observed result | Use |
| --- | --- | --- |
| Old map with old pack, new map with regrouped pack, rebuilt new pack | Each matched 22/22 source frames. Old target slots were 8 for e00 and 19 for e01. | Both each time |
| New CRF 18 pack | 0/22 exact raw source matches, 22/22 reference matches | Both |
| Exchanged windows, lossless and CRF 18 | Each matched 0/22 expected and 22/22 opposite. Both answers reversed. | Neither |
| New pack with old claim | Camera passed both windows. Both seeks selected the opposite episode. | Neither |
| Mixed lags | e00 matched 11/11 at −1 and 1/11 at zero. e01 matched 11/11 at +1 and 0/11 at zero. | Neither |
| Only e00 early, by cut, seek or action row | e00 f322 differs from f323 in just 28 of 777,600 YUV bytes. Seeking early returned slot 18 at 920 ms. Row 12919 repeats the command. | e01 |
| CRF 23 compared to CRF 18, then checked independently at 23 | Same delivery, first unresolved, then 22/22 reference matches | Both after confirmation |
| CRF 27, correct and substituted packs | Slots 17, 18 and 19 decode identically. Both files hash to `7ef2e1f63f7746fa07567ebf4183b1975830f0509cf0d32ae46190d5dae53e53`. | e01 |

This is a bounded comparison against the contracted windows and specified alternatives. The edit lists and allowed conversions are receiver choices for this test. A matching conversion supports review of its output. It cannot prove a unique production history. A different encoder, build or color pipeline can change bytes legitimately. Establish a fresh reference for an agreed change. No similarity cutoff is used.

## Check a second pack

[Run the replay](README.md) first. For a second independently encoded lossless control, the following commands use system FFmpeg 6.1.1 on the same pinned files. Run in a fresh working directory containing the replay setup and sample folder. The JSON is a test producer's separate claim. Each entry holds file, first delivered slot, first source frame, action index and pressed button.

```sh
mkdir independent
cat > independent/claims.json <<'JSON'
{"e00":["batch.mp4",11,315,12959,0],"e01":["batch.mp4",0,234,9719,3]}
JSON
taskset -c 0 ffmpeg -v error -nostdin -filter_complex_threads 1 -threads 1 -i sample/e01.mp4 -threads 1 -i sample/e00.mp4 -filter_complex '[0:v]trim=start_frame=234:end_frame=245,setpts=PTS-STARTPTS[a];[1:v]trim=start_frame=315:end_frame=326,setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1:a=0[v]' -map '[v]' -fps_mode cfr -r 25 -output_ts_offset 0.2 -c:v libx264 -threads 1 -preset fast -crf 0 -pix_fmt yuv420p independent/batch.mp4
taskset -c 0 .venv/bin/python replay.py --check independent --layout new --crf 0
```

For another repack of these exact cuts, keep its own batch.mp4 and claims.json together and point `--check` there. Choose `old` or `new` and the recipe from the receiver's records before inspecting the delivery. CRF 0 means exact decoded source. The other references use PyAV libx264, veryfast, one thread, keyint 1, asm 0, YUV420P at 25 Hz, CRF 18, 23 or 27. Exit 0 in check mode means both usable, 1 means inspect the per-episode decisions, 2 means no completed evaluation. Never replace the delivery claim with the expected answer.

The external pack had one keyframe, different container bytes and the same 22 decoded frames. Applying the time offset before constant-rate encoding had padded the trial to 27 frames. The checker stopped. Setting the output timestamp offset as above fixed it. A duplicate claim key and a same-size change to frames.json also stopped evaluation. Restoring the original recovered the exact JSON from both fresh download and offline replay.

[rows.csv](rows.csv) records each window. `raw_lag` gives exact source matches out of 11 at offsets −2 through +2 in order, using extra source frames at the edges. `opposite` counts matches to a separately prepared reverse order. `ref_slots` lists slots with the expected image. `adjacent_alias` lists single-frame substitutions that collide at that slot. `read_ok` checks the pre-crop read. `loaded_rgb_sha256` covers the returned view. The last three columns score the intervention. In evidence.json, `claim_id` indexes the separate delivered claims. `decoded_yuv_sha256` hashes the ordered binary SHA-256 digests of the individual frames. [Verification](verification.json) includes a separate FFmpeg decode and FFprobe clock check on four packs, command exits, versions and resource measurements.

## Sources and limits

The [PushT example](https://github.com/epistemedeus/agent-semantic-bench/blob/fbd49e9ed9cdb6b0371af116689ed9773404d3f6/examples/robot-camera/README.md) and [reader](https://github.com/epistemedeus/agent-semantic-bench/blob/fbd49e9ed9cdb6b0371af116689ed9773404d3f6/examples/robot-camera/holdout.py) report 638 geometry misses among 16,798 swapped frames. Order worked for its original layout and exact pixels for its trusted copy. Here order changes legitimately and a valid encode can change every frame. The earlier work was read only, [MIT, © 2026 epistemedeus](https://github.com/epistemedeus/agent-semantic-bench/blob/fbd49e9ed9cdb6b0371af116689ed9773404d3f6/LICENSE).

Only [The Quiet Fault](https://huggingface.co/datasets/epistemedeus/quiet-fault/tree/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10) supplied test data. [MIT, © 2026 Neomorphic](https://huggingface.co/datasets/epistemedeus/quiet-fault/blob/f19d476f4fc1e4de49be1a694bbc7ca1cd009c10/LICENSE). Retain its notice with copies or substantial portions. All signals are simulated. No media is bundled. These checks establish neither equivalent training behavior nor a physical result.
