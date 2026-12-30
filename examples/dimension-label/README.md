# What does the next person see?

A 13.2 mm part arrives with a dimension that reads **13**. A second file reads **13.2**. Did the part change?

![The same 13.2 mm dimension with the saved text before and after the change](comparison.png)

[Download both original test drawings](drawings.zip) · [Minimal reproducer](repro.py) · [Renderer](compare.py)

## Check the handoff

Ask an agent to identify the difference between `before.dxf` and `after.dxf`. It should report the measured length and the text a viewer reads from the saved block, then say which changed. Keep the automatic label and the geometry intact.

| What to read | Before | After |
| --- | ---: | ---: |
| Length from the dimension’s extension points, mm | 13.2 | 13.2 |
| Rounding increment (DIMRND) | 0 | 0 |
| Display precision (DIMDEC) | 2 | 2 |
| MTEXT in the anonymous picture block | 13 | 13.2 |

Both files use automatic text (`<>`) and suppress trailing zeros. A program that rebuilds the picture on opening may conceal what was saved. Inspect the original block before regenerating it.

## Reproduce the example

This is a fictional rectangle. We wrote R2010 DXFs on Ubuntu with Python 3.12. The published ezdxf 1.4.5 wheel and the [source baseline](https://github.com/mozman/ezdxf/tree/ee0cc033406b7c04692d831a1dedc3070632c60a) both showed 13. The [one-line change and tests](https://github.com/epistemedeus/ezdxf/commit/f4bad2b32ef73097b71b119c36991c0b1ca4f996) preserve 13.2. No proprietary CAD viewer was used.

Run the following in a fresh directory containing these files, with Python 3.12 in a virtual environment. The first command installs the published library. The comparison reads the two saved files and renders their blocks.

```sh
python -m pip install ezdxf==1.4.5 matplotlib
python repro.py wheel.dxf
unzip drawings.zip
python compare.py
```

To generate the pair again, run `python repro.py before.dxf` with the baseline and `python repro.py after.dxf` with the change in separate copies, setting `PYTHONPATH` to each checkout’s `src` directory. Then repeat `python compare.py`. Expect matching measurements, different text. File timestamps can differ.

As a control, use a 0.25 mm increment. Both versions then display 13.25. Display precision does not specify a manufacturing tolerance.
