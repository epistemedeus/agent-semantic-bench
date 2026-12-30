import ezdxf
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

fig = plt.figure(figsize=(12, 3.6), dpi=120, facecolor="white")
for i, (name, title) in enumerate([("before", "Before"), ("after", "After")]):
    doc = ezdxf.readfile(name + ".dxf")
    msp = doc.modelspace()
    dim = msp.query("DIMENSION")[0]
    print(
        name,
        dim.get_measurement(),
        dim.get_geometry_block().query("MTEXT")[0].plain_text(),
    )
    ax = fig.add_axes([0.015 + 0.5 * i, 0.03, 0.47, 0.79])
    cfg = Configuration(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.BLACK,
        min_lineweight=1.0,
    )
    Frontend(
        RenderContext(doc), MatplotlibBackend(ax, adjust_figure=False), config=cfg
    ).draw_layout(msp)
    ax.set_xlim(-1.4, 14.6)
    ax.set_ylim(-2.65, 5.3)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")
    fig.text(
        0.25 + i * 0.5,
        0.895,
        title,
        ha="center",
        va="center",
        fontsize=17,
        weight="bold",
        color="#23415b",
    )
fig.add_artist(
    plt.Line2D(
        [0.5, 0.5],
        [0.09, 0.93],
        transform=fig.transFigure,
        color="#ccd6de",
        linewidth=1,
    )
)
fig.savefig("comparison.png")
