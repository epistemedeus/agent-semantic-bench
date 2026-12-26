# Can a corrected part get through review exactly once?

A supplier sends a replacement model. The file opens, but the package fails a check. The supplier fixes the file and sends it again under the same delivery ID. Can your agent hold the bad copy, release the correction and recognize a later duplicate?

| Event in the synthetic queue | Decision | Send to review |
| --- | --- | --- |
| D14, file differs from its manifest | BYTES | No |
| D14, corrected package | READY | Yes |
| D15, same order already released | READY | No |

The [short buyer brief](buyer-brief.md) asks for a Python program that makes these decisions across a whole queue. Give that file alone to a fresh solver with Python 3.12 and `cadquery-ocp-novtk==7.9.3.1.1`. Save its response as `receive.py`. To test implementation from detailed instructions instead, use the [full Harbor task](harbor-task/instruction.md).

## Run the comparison

In Bash, from the repository root with Docker installed, run the following block. The image build downloads dependencies. The checks use local, invented parts and run offline.

```bash
example="$PWD/examples/cad-receiving"
docker build -t cad-receiving-tests "$example/harbor-task/tests"

score_delivery() {
  docker run --rm --network none --cpus 1 --memory 2g \
    --mount "type=bind,src=$1,dst=/app/receive.py,readonly" \
    cad-receiving-tests bash -ec \
    '/tests/test.sh && cat /logs/verifier/details.json'
}

score_delivery "$example/harbor-task/solution/receive.py"
score_delivery "$example/weak_receive.py"
```

The reference matches all 19 events and earns 1.0. The file-read baseline matches four and earns 0.0. A run earns 1.0 only when every decision matches.

To evaluate your own program, use the same shell.

```bash
score_delivery "$PWD/receive.py"
```

Read the first differing row in `rows`. Check both the reason and the release flag. An early release can also block the correct handoff later.

This exercise has its own score. The [ten-task scoreboard](../../README.md#benchmark-scoreboard) stays separate.
