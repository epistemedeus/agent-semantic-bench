# Which camera windows should a buyer reject?

**Source order caught 16,798 of 16,798 misplaced frames. The fixed 5 px test caught 16,160 (96.20%).** Reject the exchanged windows. Both checks found every affected episode. A matching clock and row count gave no warning. Restoring the original window assignments cleared all flags.

## Measured flags

Each run covers 16,798 frames in 138 episodes. Cells show counts of flagged frames and episodes, in that order. An episode is flagged if at least one frame is flagged. Flags on the original or restored rows are false positives. The restored run repeats the same clean rows.

| Check | Original | Swapped | Restored |
| --- | ---: | ---: | ---: |
| Source order | 0 frames, 0 episodes | 16,798 frames, 138 episodes | 0 frames, 0 episodes |
| Trusted decoded frame hashes | 0 frames, 0 episodes | 16,798 frames, 138 episodes | 0 frames, 0 episodes |
| Blue pusher beyond 5 px | 0 frames, 0 episodes | 16,160 frames, 138 episodes | 0 frames, 0 episodes |
| Count and local time | 0 frames, 0 episodes | 0 frames, 0 episodes | 0 frames, 0 episodes |

All 69 swaps were detected in both directions by the first three checks. The visual test missed 638 frames spread across 79 episodes. No frame lacked enough blue pixels. The original maximum error was 3.5794 px. The swapped median was 30.7355 px.

## A wrong picture that looks right

Episode 19, local frame 74, kept row 2597 and its action [261, 242]. The reader delivered frame 12519 from episode 105. Its decoded pixels differed from the expected image, yet the blue center at (50, 44) was just 0.1016 px from the scaled state (49.9745, 43.9017). Two trajectories can put the pusher in nearly the same place.

Episode 138 receiving episode 141 had the most misses, 36 of 186. The largest missed fraction was 17 of 78 in each direction between 92 and 148. An episode alarm cannot identify every bad row.

## Fixed test

Reserve episodes 1 and 43 for calibration and remove them before grouping the 206 episodes by exact row count. Visit lengths in ascending order. Within each length sort episode IDs and pair adjacent IDs without reuse, leaving the last ID out for odd groups. This left 66 unpaired episodes. No score affected selection or threshold. The earlier work already inspected clean frames across this shard. These results apply to held-out swaps within a single simulation. Testing another robot would require fresh reference data.

For each pair exchange only the camera start and stop times. Apply the exchange again for restoration. Keep all state, action and timestamp rows fixed. Count current frames including final observations. Each wrong source assignment is a positive even when two positions coincide.

The reader visits the declared windows in video order, binds each frame to its target row by local index and verifies complete coverage. All 25,650 decoded presentation times lie on the 10 Hz grid. Each window has the expected count. The largest local time error across the shard was below 0.8 microseconds against a 100 microsecond tolerance. Malformed spans or incomplete decoding stop the run. Only paired rows enter the scores.

* Source order compares the actual video index with the global row index. This works because the original shared video follows row order with no gaps or preroll. The check receives no pair list as an answer key.
* The RGB check compares each delivered picture with a SHA-256 reference from a separate sequential decode in trusted row order.
* The visual check uses signed channel differences on 96 by 96 RGB images. Select B-R > 90 and B-G > 65. Average pixel centers (column + 0.5, row + 0.5) over at least three pixels. Flag Euclidean distance strictly above 5 from state (x, y) times 96/512. Missing centers count as unscorable and undetected. Decisions use unrounded distances.

## Replication and limits

A separate calculation grouped rows from episode IDs, summed the mask along each axis and reproduced every holdout episode count. It also reproduced the earlier one-way 1 receiving 43 result, 118 of 118 over threshold with a minimum of 18.8971 px. That perfect frame result did not generalize. This replay uses PyAV and Parquet directly. It tests the mapping between streams and does not require LeRobot.

On a frozen delivery compare trusted hashes of all files, including the episode table. A saved metadata edit changes that table's hash. The video alone stays unchanged, and all original file hashes still pass an in-memory mapping swap. Check the mapping actually consumed.

A legitimate reorder needs a trusted episode-to-window manifest. Re-encoding can change file and pixel hashes even for correct content. Without the original mapping, a visual mismatch can prompt investigation if geometry, color and state conventions still hold. A close match cannot establish ownership. No re-encoding was tested. Restore from trusted records only.

The unchanged action hash covers ordered paired action rows as little-endian float32 pairs. It shows the experiment held those values fixed. Neither camera agreement nor that hash validates commands, timing of actuation or task success.
