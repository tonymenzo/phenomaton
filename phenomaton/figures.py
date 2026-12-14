"""Figures for a Phenomaton note: the house style, the watermark, and saving.

    from phenomaton import figures
    figures.use()                                  # the house style (pheno.mplstyle)
    fig, ax = plt.subplots()
    ...
    figures.exclusions(ax, '../records/constraints', 'm_Zp_GeV', 'g_BL')   # the constraint entries' bounds
    figures.save(fig, 'figs/exclusion')            # exclusion.pdf and exclusion.png

The style keeps matplotlib's default font for text and for mathematics: `$m_{Z'}$ [TeV]` is TeX, parsed by
mathtext and set in the same font, with no LaTeX installed. `save` writes a vector PDF for the note and a PNG to
look at. Figures carry no logo by default; `watermark(ax)`, or `save(..., mark=True)`, puts it light grey in a
top corner clear of the data.

Your own style: a matplotlib style file at ~/.config/phenomaton/figures.mplstyle (or the file PHENOMATON_STYLE
names; template STYLE.example.mplstyle) is applied on top of the house style by `use()`, so it need only hold the
settings you change. Without it the figures are the house style's. A file matplotlib cannot read is reported on
stderr and ignored.

CLI
  python -m phenomaton.figures style      # print the path of pheno.mplstyle, for plt.style.use(...)
  python -m phenomaton.figures style --user   # print the path of your style file, if there is one
"""
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'note_assets'
STYLE = ASSETS / 'pheno.mplstyle'
LOGO = ASSETS / 'logo.png'
CORNERS = {'upper right': (0.985, 0.975, 1.0, 1.0), 'upper left': (0.015, 0.975, 0.0, 1.0),
           'lower right': (0.985, 0.025, 1.0, 0.0), 'lower left': (0.015, 0.025, 0.0, 0.0)}
_MARK = '_phenomaton_watermark'


def user_style():
    """Your style file: PHENOMATON_STYLE, else ~/.config/phenomaton/figures.mplstyle; None when there is none."""
    import os
    if os.environ.get('PHENOMATON_STYLE'):
        f = Path(os.environ['PHENOMATON_STYLE']).expanduser()
    else:
        f = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'phenomaton' / 'figures.mplstyle'
    try:
        return f if f.is_file() else None
    except OSError:                         # a home the process may not read
        return None


def use():
    """Apply the house style, then your own on top of it, to every figure made after it."""
    import matplotlib.pyplot as plt
    plt.style.use(STYLE)
    mine = user_style()
    if mine is not None:
        try:
            plt.style.use(mine)
        except Exception as exc:            # a bad file never costs the figure
            print(f'phenomaton.figures: ignoring {mine}: {exc}', file=sys.stderr)
            plt.style.use(STYLE)


def _occupied(ax, loc, size):
    """How much of the axes' content falls in the corner box the logo would take: points of lines and
    collections, and the legend and texts, counted in axes fraction."""
    import numpy as np
    x, y, ha, va = CORNERS[loc]
    bbox = ax.get_window_extent()
    w = size * bbox.height / bbox.width * 1.15
    h = size * 1.15
    x0, y0 = x - ha * w, y - va * h
    inside = lambda px, py: (px >= x0) & (px <= x0 + w) & (py >= y0) & (py <= y0 + h)
    to_axes = ax.transAxes.inverted()
    n = 0
    for line in ax.get_lines():
        xy = line.get_xydata()
        if len(xy) > 1:                     # dense sampling, so a line crossing the box is seen
            t = np.linspace(0, 1, 40 * len(xy))
            xy = np.column_stack([np.interp(t, np.linspace(0, 1, len(xy)), xy[:, k]) for k in (0, 1)])
        if len(xy):
            p = to_axes.transform(line.get_transform().transform(xy))
            n += int(inside(p[:, 0], p[:, 1]).sum())
    for coll in ax.collections:
        off = coll.get_offsets()
        if len(off):
            p = to_axes.transform(coll.get_offset_transform().transform(off))
            n += int(inside(p[:, 0], p[:, 1]).sum())
    boxes = [a.get_window_extent() for a in ax.texts]
    if ax.get_legend() is not None:
        boxes.append(ax.get_legend().get_window_extent())
    for b in boxes:
        (bx0, by0), (bx1, by1) = to_axes.transform([[b.x0, b.y0], [b.x1, b.y1]])
        if bx0 < x0 + w and bx1 > x0 and by0 < y0 + h and by1 > y0:
            n += 1000
    return n


def best_corner(ax, size=0.13):
    """The corner for the logo: top right or top left when either is clear of the data, else the emptiest."""
    ax.figure.canvas.draw()
    order = ['upper right', 'upper left', 'lower right', 'lower left']
    counts = {loc: _occupied(ax, loc, size) for loc in order}
    for loc in order[:2]:
        if counts[loc] == 0:
            return loc
    return min(order, key=lambda loc: (counts[loc], order.index(loc)))


def watermark(ax, loc='auto', size=0.13, alpha=0.2):
    """The logo in a corner of an axes, `size` as a fraction of the axes height. loc 'auto' (the default)
    takes the top right or top left when either is clear of the data (best_corner); or name the corner."""
    import matplotlib.image as mpimg
    from matplotlib.offsetbox import AnnotationBbox, OffsetImage
    if loc == 'auto':
        loc = best_corner(ax, size)
    if loc not in CORNERS:
        raise ValueError(f"loc is 'auto' or one of {sorted(CORNERS)}")
    old = getattr(ax, _MARK, None)
    if old is not None:
        old.remove()
    img = mpimg.imread(LOGO)
    height_px = ax.get_window_extent().height
    zoom = size * height_px / img.shape[0]
    x, y, ha, va = CORNERS[loc]
    box = AnnotationBbox(OffsetImage(img, zoom=zoom, alpha=alpha), (x, y), xycoords='axes fraction',
                         box_alignment=(ha, va), frameon=False, zorder=0.5, annotation_clip=False)
    ax.add_artist(box)
    setattr(ax, _MARK, box)
    return box


MIN_PT = 8


def smallest_text(fig):
    """The smallest font size, in points, of the visible text of a figure: labels, ticks, legends, annotations."""
    fig.canvas.draw()
    sizes = [t.get_fontsize() for t in fig.findobj(lambda a: hasattr(a, 'get_fontsize') and hasattr(a, 'get_text'))
             if t.get_visible() and t.get_text().strip()]
    return min(sizes) if sizes else None


def save(fig, path, loc='auto', formats=('pdf', 'png'), mark=False):
    """Write path.pdf and path.png and return the paths. With mark=True, first watermark every axes that has
    none (in `loc`, by default the clearest top corner)."""
    if mark:
        for ax in fig.axes:
            if ax.get_visible() and getattr(ax, _MARK, None) is None and ax.get_label() != '<colorbar>':
                watermark(ax, loc)
    small = smallest_text(fig)
    if small is not None and small < MIN_PT:
        print(f'phenomaton.figures: {Path(path).name}: smallest text is {small:.1f} pt at the figure\'s own size '
              f'(at least {MIN_PT} pt reads in print); enlarge it or draw the figure smaller', file=sys.stderr)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = []
    for fmt in formats:
        p = path.with_suffix('.' + fmt)
        fig.savefig(p)
        out.append(str(p))
    return out


def exclusions(ax, entries, x, y, alpha=0.35, top=None, bottom=None, label=True):
    """Fill the region each constraint entry excludes in the plane (x, y), for the entries whose data is a curve
    in those two parameters; projected bounds are drawn as dashed lines, not filled. `entries` is a directory of
    entries or a list of them. Returns the ids drawn."""
    from phenomaton import constraints
    import numpy as np
    if isinstance(entries, (str, Path)):
        entries = constraints.load(entries)
    y0, y1 = ax.get_ylim()
    top = top if top is not None else y1
    bottom = bottom if bottom is not None else y0
    drawn = []
    for e in entries:
        data = e.get('data') or {}
        if e.get('applies') == 'no' or 'curve' not in data or (data.get('x'), data.get('y')) != (x, y):
            continue
        c = np.asarray(data['curve'], dtype=float)
        name = e['id'] if label else None
        if e.get('status') == 'projected':
            ax.plot(c[:, 0], c[:, 1], ls='--', label=name)
        elif data['excluded'] == 'inside':
            ax.fill(c[:, 0], c[:, 1], alpha=alpha, label=name)
        else:
            edge = top if data['excluded'] == 'above' else bottom
            ax.fill_between(c[:, 0], c[:, 1], edge, alpha=alpha, label=name)
        drawn.append(e['id'])
    return drawn


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if argv[:2] == ['style', '--user']:
        mine = user_style()
        if mine is not None:
            print(mine)
        return 0
    if argv[:1] == ['style']:
        print(STYLE)
        return 0
    print(__doc__)
    return 0


if __name__ == '__main__':
    sys.exit(main())
