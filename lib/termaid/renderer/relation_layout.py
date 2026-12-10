"""Layered layout and routing shared by class and ER diagrams.

Boxes sit in layers (rows for TB, columns for LR). Layers come from the
longest path through the links, so every link runs from one layer to a
later one: no link joins two boxes of the same layer, where it would have
to cross the boxes between them. A link that spans several layers passes
through a reserved slot in each layer it crosses. Inside the gap between
two layers each sideways jog gets its own track, and a label that cannot
ride on its own jog gets a label row (TB) or sits on the line into its box
(LR), with the layout widened when it would otherwise run into a line.

Boxes can sit in groups, nested in each other, each drawn as a titled
frame. A group's boxes stay next to each other in every layer it spans and
its frame stands at one place across those layers, so no other box falls
inside it; the gaps between layers hold rows (TB) or columns (LR) of their
own for the frame borders, apart from the jog tracks and labels.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace

from ..utils import display_width

MARGIN = 2
_DUMMY = "\x00"


@dataclass
class Link:
    a: str                 # start end (class source, ER first entity)
    b: str                 # finish end
    a_above: bool = True   # layering preference: a's layer before b's
    label: str = ""
    card_a: str = ""       # text drawn beside the a end
    card_b: str = ""


@dataclass
class Group:
    """Boxes drawn inside one frame. A link end may name a group's id: the
    line then ends at the group's frame."""
    id: str
    title: str
    members: list[str] = field(default_factory=list)   # boxes directly inside
    groups: list["Group"] = field(default_factory=list)


@dataclass
class Frame:
    id: str
    title: str
    top: int
    left: int
    bottom: int
    right: int


@dataclass
class End:
    row: int
    col: int
    toward: str            # where a marker here points: "up", "down", "left", "right"


@dataclass
class Route:
    points: list[tuple[int, int]]   # (row, col) polyline from the a end to the b end
    a: End
    b: End
    label_at: tuple[int, int] | None = None
    card_a_at: tuple[int, int] | None = None
    card_b_at: tuple[int, int] | None = None


@dataclass
class Layout:
    positions: dict[str, tuple[int, int]]
    sizes: dict[str, tuple[int, int]]
    width: int
    height: int
    routes: list[Route | None] = field(default_factory=list)
    frames: list[Frame] = field(default_factory=list)


@dataclass
class _Tree:
    """The groups in pre-order, each with the groups it is in and itself
    (``paths``), and for each item the groups it is in, outermost first."""
    groups: list[Group]
    paths: list[tuple[int, ...]]
    chain: dict[str, tuple[int, ...]]


def _tree(groups: list[Group], sizes: dict[str, tuple[int, int]]) -> _Tree:
    """A box listed in two groups is in the first."""
    flat: list[Group] = []
    paths: list[tuple[int, ...]] = []
    chain: dict[str, tuple[int, ...]] = {}
    stack = [(g, ()) for g in reversed(groups)]
    while stack:
        g, up = stack.pop()
        i = len(flat)
        flat.append(g)
        paths.append(up + (i,))
        for m in g.members:
            if m in sizes and m not in chain:
                chain[m] = paths[i]
        stack.extend((c, paths[i]) for c in reversed(g.groups))
    return _Tree(flat, paths, chain)


def _common(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[int, ...]:
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return a[:n]


# ── layering ──────────────────────────────────────────────────────

def _layering(names: list[str], links: list[Link]) -> tuple[dict[str, int], list[tuple[str, str, int]]]:
    """Return ({name: layer}, [(upper, lower, link_index)]) with every pair downwards.

    Cycles are broken by turning round the links a depth-first search meets
    going back up its own path; layers are the longest path from the
    sources, then a node with more links below it than above moves down
    next to its targets so its links stay short.
    """
    index = {n: i for i, n in enumerate(names)}
    wanted: list[tuple[str, str, int]] = []
    for i, link in enumerate(links):
        if link.a == link.b or link.a not in index or link.b not in index:
            continue
        u, v = (link.a, link.b) if link.a_above else (link.b, link.a)
        wanted.append((u, v, i))

    out: dict[str, list[tuple[str, int]]] = {n: [] for n in names}
    indeg = {n: 0 for n in names}
    for u, v, i in wanted:
        out[u].append((v, i))
        indeg[v] += 1

    state: dict[str, int] = {}
    back: set[int] = set()
    roots = [n for n in names if indeg[n] == 0] + [n for n in names if indeg[n]]
    for root in roots:
        if root in state:
            continue
        state[root] = 1
        stack = [(root, iter(out[root]))]
        while stack:
            node, it = stack[-1]
            for v, i in it:
                s = state.get(v)
                if s == 1:
                    back.add(i)
                elif s is None:
                    state[v] = 1
                    stack.append((v, iter(out[v])))
                    break
            else:
                state[node] = 2
                stack.pop()

    edges = [(v, u, i) if i in back else (u, v, i) for u, v, i in wanted]
    succ: dict[str, list[str]] = {n: [] for n in names}
    pred: dict[str, list[str]] = {n: [] for n in names}
    for u, v, _ in edges:
        succ[u].append(v)
        pred[v].append(u)

    remaining = {n: len(pred[n]) for n in names}
    ready = [n for n in names if remaining[n] == 0]
    topo: list[str] = []
    while ready:
        ready.sort(key=index.__getitem__)
        n = ready.pop(0)
        topo.append(n)
        for v in succ[n]:
            remaining[v] -= 1
            if remaining[v] == 0:
                ready.append(v)

    layer = {n: 0 for n in names}
    for n in topo:
        for v in succ[n]:
            layer[v] = max(layer[v], layer[n] + 1)
    for n in reversed(topo):
        if succ[n] and len(succ[n]) > len(pred[n]):
            layer[n] = max(layer[n], min(layer[v] for v in succ[n]) - 1)
    return layer, edges


# ── ordering ──────────────────────────────────────────────────────

def _crossings(segs: list[tuple[str, str, int]], pos: dict[str, int]) -> int:
    """Pairs of segments that cross: one starts left of the other and ends right of it.

    Counted as inversions with a Fenwick tree, in O(n log n).
    """
    pairs = sorted((pos[u], pos[l]) for u, l, _ in segs)
    size = max((l for _, l in pairs), default=0) + 1
    tree = [0] * (size + 1)
    count = 0
    for seen, (_, l) in enumerate(pairs):
        # Earlier segments start left of this one or level with it; those
        # level with it end left of it too, so every one ending right crosses.
        at, not_right = l + 1, 0
        while at > 0:
            not_right += tree[at]
            at -= at & -at
        count += seen - not_right
        at = l + 1
        while at <= size:
            tree[at] += 1
            at += at & -at
    return count


def _order(
    layers: list[list[str]],
    segs: list[list[tuple[str, str, int]]],
    chain: dict[str, tuple[int, ...]] | None = None,
) -> list[list[str]]:
    """Reorder each layer by the mean position of its neighbours to cut crossings.

    Keeps the best of a few up and down sweeps, the starting order on a tie.
    With ``chain``, the groups each item is in, a sorted layer has each
    group's items put back together, and the result once more at the end.
    """
    def positions(ls: list[list[str]]) -> dict[str, int]:
        return {item: p for layer in ls for p, item in enumerate(layer)}

    def total(ls: list[list[str]]) -> int:
        pos = positions(ls)
        return sum(_crossings(s, pos) for s in segs)

    best, best_count = layers, total(layers)
    current = [list(layer) for layer in layers]
    for sweep in range(4):
        down = sweep % 2 == 0
        pos = positions(current)
        key = _group_keys(chain, pos) if chain else {}
        order = range(1, len(current)) if down else range(len(current) - 2, -1, -1)
        for k in order:
            near: dict[str, list[int]] = {}
            for u, l, _ in segs[k - 1] if down else segs[k]:
                mine, other = (l, u) if down else (u, l)
                near.setdefault(mine, []).append(pos[other])
            keyed = [(sum(near[it]) / len(near[it]) if it in near else pos[it], p, it)
                     for p, it in enumerate(current[k])]
            current[k] = [it for _, _, it in sorted(keyed)]
            pos.update({it: p for p, it in enumerate(current[k])})
            if chain:
                current[k] = _together(current[k], pos, chain, key)
                pos.update({it: p for p, it in enumerate(current[k])})
        count = total(current)
        if count < best_count:
            best, best_count = [list(layer) for layer in current], count
        if best_count == 0:
            break
    if chain:
        pos = positions(best)
        key = _group_keys(chain, pos)
        best = [_together(layer, pos, chain, key) for layer in best]
    return best


def _group_keys(chain: dict[str, tuple[int, ...]], pos: dict[str, int]) -> dict[int, float]:
    """Each group's mean item position over all layers."""
    total: dict[int, float] = {}
    count: dict[int, int] = {}
    for item, ch in chain.items():
        p = pos[item]
        for g in ch:
            total[g] = total.get(g, 0) + p
            count[g] = count.get(g, 0) + 1
    return {g: total[g] / count[g] for g in total}


def _together(layer: list[str], pos: dict[str, int], chain: dict[str, tuple[int, ...]], key: dict[int, float]) -> list[str]:
    """A layer sorted so each group's items sit together, groups ordered by
    ``key``: one order for every layer, so frames side by side never meet."""
    def path(item: str):
        return tuple((key[g], g) for g in chain.get(item, ())) + ((pos[item], -1),)
    return sorted(layer, key=path)


# ── shared building blocks ────────────────────────────────────────

@dataclass
class _Chain:
    link: int
    items: list[str]       # upper end, dummies, lower end
    upper_is_a: bool


def _build(names: list[str], links: list[Link], tree: _Tree | None = None):
    layer, edges = _layering(names, links)
    depth = max(layer.values(), default=0) + 1
    layers: list[list[str]] = [[] for _ in range(depth)]

    # Start from breadth-first discovery order, which keeps a parent's
    # children together and in declaration order.
    succ: dict[str, list[str]] = {n: [] for n in names}
    has_pred = set()
    for u, v, _ in edges:
        succ[u].append(v)
        has_pred.add(v)
    seen: dict[str, int] = {}
    queue = [n for n in names if n not in has_pred]
    for n in queue:
        seen.setdefault(n, len(seen))
    head = 0
    while head < len(queue):
        n = queue[head]
        head += 1
        for v in succ[n]:
            if v not in seen:
                seen[v] = len(seen)
                queue.append(v)
    for n in names:
        seen.setdefault(n, len(seen))

    hint: dict[str, float] = dict(seen)
    chains: list[_Chain] = []
    for u, v, i in edges:
        items = [u]
        for k in range(layer[u] + 1, layer[v]):
            d = f"{_DUMMY}{i}:{k}"
            hint[d] = seen[u] + 0.5 + i / 1000
            layer[d] = k
            items.append(d)
        items.append(v)
        chains.append(_Chain(i, items, links[i].a == u))

    if tree:
        _group_items(tree, chains, layer, hint)
    for item in sorted(layer, key=hint.__getitem__):
        layers[layer[item]].append(item)
    segs: list[list[tuple[str, str, int]]] = [[] for _ in range(max(depth - 1, 0))]
    for ch in chains:
        for j in range(len(ch.items) - 1):
            segs[layer[ch.items[j]]].append((ch.items[j], ch.items[j + 1], ch.link))
    layers = _order(layers, segs, tree.chain if tree else None)
    return layers, segs, chains


def _group_items(tree: _Tree, chains: list[_Chain], layer: dict[str, int], hint: dict[str, float]) -> None:
    """Put each line's pass-through slots in the innermost group holding
    both its ends, and give a group an empty slot in each layer it spans
    but has nothing in, so that no other box can take its place there."""
    chain = tree.chain
    for ch in chains:
        inner = _common(chain.get(ch.items[0], ()), chain.get(ch.items[-1], ()))
        if inner:
            for d in ch.items[1:-1]:
                chain[d] = inner
    covered: dict[int, set[int]] = {}
    for item, k in layer.items():
        for g in chain.get(item, ()):
            covered.setdefault(g, set()).add(k)
    for g, ks in covered.items():
        for k in range(min(ks), max(ks) + 1):
            if k not in ks:
                slot = f"{_DUMMY}g{g}:{k}"
                layer[slot] = k
                chain[slot] = tree.paths[g]
                hint[slot] = len(hint)


def _ports(
    boxes: dict[str, tuple[int, int]],
    layers: list[list[str]],
    segs: list[list[tuple[str, str, int]]],
    links: list[Link],
    span_of: dict[str, int],
    min_spacing: int,
    card_room: bool,
    wide: dict[tuple[str, str], int] | None = None,
) -> dict[tuple[str, int, str], int]:
    """Offset from a box's centre for each link end on its two faces.

    Ends on one face are ordered by where the other end sits, so lines
    leaving one box do not cross, and spaced to leave room for a
    cardinality beside each line. Returns {(item, link, face): offset},
    face being "next" (towards the following layer) or "prev".
    """
    pos = {item: p for layer in layers for p, item in enumerate(layer)}
    faces: dict[tuple[str, str], list[tuple[int, int, int]]] = {}
    for k, boundary in enumerate(segs):
        for u, l, i in boundary:
            faces.setdefault((u, "next"), []).append((pos[l], i, k))
            faces.setdefault((l, "prev"), []).append((pos[u], i, k))
    offsets: dict[tuple[str, int, str], int] = {}
    for (item, face), ends in faces.items():
        ends.sort()
        n = len(ends)
        if item not in boxes or n == 1:
            for _, i, _ in ends:
                offsets[(item, i, face)] = 0
            continue
        cards = [0] * n
        if card_room:
            cards = [display_width(links[i].card_a if links[i].a == item else links[i].card_b)
                     for _, i, _ in ends]
        spacing = max(min_spacing, max(cards) + 2, (wide or {}).get((item, face), 0))
        # Ends spread evenly about the centre cell stay off both corners.
        centre = span_of[item] // 2
        room = 2 * min(centre - 1, span_of[item] - 2 - centre) + 1
        if (n - 1) * spacing > room:
            spacing = max(min(2, min_spacing), room // (n - 1))
        spread = [int((j - (n - 1) / 2) * spacing) for j in range(n)]
        # The last cardinality must still end inside the box.
        over = centre + spread[-1] + cards[-1] - (span_of[item] - 1)
        shift = -min(max(over, 0), centre + spread[0] - 1)
        for (_, i, _), off in zip(ends, spread):
            offsets[(item, i, face)] = off + shift
    return offsets


def _fit_ends(
    sizes: dict[str, tuple[int, int]],
    segs,
    links: list[Link],
    axis: int,
    spacing: dict[tuple[str, str], int] | None = None,
) -> dict[str, tuple[int, int]]:
    """Grow each box along ``axis`` (0 width, 1 height) so the ends on one
    face fit with a blank cell between them and the corners.

    Along a width the cardinality written beside each end must fit
    between it and the next end too, and ``spacing`` can ask for wider
    spacing on a face: {(item, face): cells from one end to the next}.
    """
    faces: dict[tuple[str, str], list[int]] = {}
    for boundary in segs:
        for u, l, i in boundary:
            faces.setdefault((u, "next"), []).append(i)
            faces.setdefault((l, "prev"), []).append(i)
    grown = dict(sizes)
    for (item, face), idxs in faces.items():
        if item not in grown:
            continue
        card = 0
        if axis == 0:
            card = max(display_width(links[i].card_a if links[i].a == item else links[i].card_b) for i in idxs)
        step = max(2, card + 1, (spacing or {}).get((item, face), 0))
        dims = list(grown[item])
        dims[axis] = max(dims[axis], (len(idxs) - 1) * step + 3)
        grown[item] = (dims[0], dims[1])
    return grown


def _assign_tracks(
    intervals: dict[int, tuple[int, int]],
    ends: dict[int, tuple[int, int]] | None = None,
) -> dict[int, int]:
    """Give each sideways run a track so overlapping runs never share one.

    ``intervals`` maps a key to the inclusive (low, high) span of a run;
    runs on one track are at least one blank cell apart so their corners do
    not touch. ``ends`` gives each run's (entry, exit) position across the
    gap: a run entering inside another must take an earlier track and one
    leaving inside it a later track, or it would cut through that run. A
    run entering where another leaves must take an earlier track too, or
    the two would share the row (column) between their tracks; that rule
    wins over the crossing rules, since a crossing there cannot be avoided
    but a shared stretch of line can. Returns
    {key: track_index}.
    """
    keys = sorted(intervals, key=lambda k: intervals[k])
    after: dict[int, set[int]] = {k: set() for k in keys}
    if ends:
        by_entry = sorted((ends[j][0], j) for j in keys)
        by_leave = sorted((ends[j][1], j) for j in keys)
        entries = [e for e, _ in by_entry]
        leaves = [e for e, _ in by_leave]
        for i in keys:
            low, high = intervals[i]
            exit_i = ends[i][1]
            lo, hi = bisect_left(entries, exit_i), bisect_right(entries, exit_i)
            for _, j in by_entry[lo:hi]:
                if j != i:
                    after[i].add(j)
            for _, j in by_entry[bisect_right(entries, low):bisect_left(entries, high)]:
                if j != i and not low < ends[j][1] < high and ends[j][1] != ends[i][0]:
                    after[i].add(j)
            for _, j in by_leave[bisect_right(leaves, low):bisect_left(leaves, high)]:
                if j != i and not low < ends[j][0] < high and ends[j][0] != exit_i:
                    after[j].add(i)
    # Visit runs in an order that respects the constraints where it can.
    order: list[int] = []
    state: dict[int, int] = {}
    for root in keys:
        if root in state:
            continue
        stack = [(root, iter(sorted(after[root], key=lambda k: intervals[k])))]
        state[root] = 1
        while stack:
            node, it = stack[-1]
            for nxt in it:
                if nxt not in state:
                    state[nxt] = 1
                    stack.append((nxt, iter(sorted(after[nxt], key=lambda k: intervals[k]))))
                    break
            else:
                state[node] = 2
                order.append(node)
                stack.pop()
    tracks: list[list[tuple[int, int]]] = []
    result: dict[int, int] = {}
    for key in order:
        low, high = intervals[key]
        floor = max((result[j] + 1 for j in after[key] if j in result), default=0)
        t = floor
        while t < len(tracks) and any(not (h + 2 <= low or high + 2 <= l) for l, h in tracks[t]):
            t += 1
        if t == len(tracks):
            tracks.append([])
        tracks[t].append((low, high))
        result[key] = t
    return result


def _place_across(
    layers: list[list[str]],
    extent: dict[str, int],
    sep,
    trailing,
    tree: _Tree | None,
    title_room: bool,
) -> tuple[dict[str, int], dict[int, tuple[int, int]], int]:
    """Place the items of each layer side by side, each layer centred.

    ``sep(left, right)`` is the room between two neighbours, None standing
    for a frame, and ``trailing(item)`` the room after the last. A group
    takes one slot in each layer it spans, as wide as its widest layer plus
    its border and a blank on each side, and that slot stands at one place
    in all those layers: where it starts later in one layer, it and what
    follows it move over in the others. Returns ({item: offset}, {group:
    (first, last) cell of its frame}, total width).
    """
    if not tree:
        offset: dict[str, int] = {}
        ends = []
        for layer in layers:
            x = MARGIN
            for p, item in enumerate(layer):
                offset[item] = x
                x += extent[item] + (sep(item, layer[p + 1]) if p + 1 < len(layer) else trailing(item))
            ends.append(x)
        width = max(ends, default=MARGIN) - MARGIN
        for layer, end in zip(layers, ends):
            shift = (width + MARGIN - end) // 2
            for item in layer:
                offset[item] += shift
        return offset, {}, width
    chain = tree.chain

    def place(rows: list[tuple[int, list[str]]], depth: int, group: int):
        slotted: list[list[tuple[str | int, list[str]]]] = []
        inner: dict[int, list[tuple[int, list[str]]]] = {}
        for k, items in rows:
            slots: list[tuple[str | int, list[str]]] = []
            for it in items:
                ch = chain.get(it, ())
                c: str | int = ch[depth] if len(ch) > depth else it
                if isinstance(c, int) and slots and slots[-1][0] == c:
                    slots[-1][1].append(it)
                else:
                    slots.append((c, [it]))
                    if isinstance(c, int):
                        inner.setdefault(c, []).append((k, slots[-1][1]))
            slotted.append(slots)
        placed = {g: place(r, depth + 1, g) for g, r in inner.items()}

        def size(c) -> int:
            return placed[c][0] if isinstance(c, int) else extent[c]

        xs: list[list[int]] = []
        ends: list[int] = []
        for slots in slotted:
            x, row_x = 0, []
            for p, (c, _) in enumerate(slots):
                row_x.append(x)
                x += size(c)
                if p + 1 < len(slots):
                    nxt = slots[p + 1][0]
                    x += sep(None if isinstance(c, int) else c, None if isinstance(nxt, int) else nxt)
                elif not isinstance(c, int):
                    x += trailing(c)
            xs.append(row_x)
            ends.append(x)
        where: dict[int, list[tuple[int, int]]] = {}
        for j, slots in enumerate(slotted):
            for p, (c, _) in enumerate(slots):
                if isinstance(c, int):
                    where.setdefault(c, []).append((j, p))
        moved = True
        while moved:
            moved = False
            for g, spots in where.items():
                at = max(xs[j][p] for j, p in spots)
                for j, p in spots:
                    d = at - xs[j][p]
                    if d:
                        xs[j][p:] = [x + d for x in xs[j][p:]]
                        ends[j] += d
                        moved = True
        # Centre each layer, or each run of layers a group ties together.
        width = max(ends, default=0)
        tied = list(range(len(xs)))

        def root(j: int) -> int:
            while tied[j] != j:
                tied[j] = tied[tied[j]]
                j = tied[j]
            return j
        for spots in where.values():
            for j, _ in spots[1:]:
                tied[root(j)] = root(spots[0][0])
        reach: dict[int, int] = {}
        for j in range(len(xs)):
            reach[root(j)] = max(reach.get(root(j), 0), ends[j])
        for j, row_x in enumerate(xs):
            shift = (width - reach[root(j)]) // 2
            xs[j] = [x + shift for x in row_x]
        rel: dict[str, int] = {}
        frames: dict[int, tuple[int, int]] = {}
        for j, slots in enumerate(slotted):
            for p, (c, _) in enumerate(slots):
                if not isinstance(c, int):
                    rel[c] = xs[j][p]
        for g, spots in where.items():
            j, p = spots[0]
            at = xs[j][p]
            w, g_rel, g_frames = placed[g]
            for it, x in g_rel.items():
                rel[it] = at + x
            for h, (lo, hi) in g_frames.items():
                frames[h] = (at + lo, at + hi)
            frames[g] = (at, at + w - 1)
        if group < 0:
            return width, rel, frames
        # A frame: border and blank on each side, and room for its title
        # where the title runs across the layers.
        full = max(width + 4, display_width(tree.groups[group].title) + 6 if title_room else 0)
        off = 2 + (full - 4 - width) // 2
        return (full, {it: x + off for it, x in rel.items()},
                {h: (lo + off, hi + off) for h, (lo, hi) in frames.items()})

    width, rel, frames = place(list(enumerate(layers)), 0, -1)
    return ({it: x + MARGIN for it, x in rel.items()},
            {g: (lo + MARGIN, hi + MARGIN) for g, (lo, hi) in frames.items()}, width)


@dataclass
class _Spans:
    first: dict[int, int]       # group: its first layer
    last: dict[int, int]
    nest_top: dict[int, int]    # group: frames inside it that open on its first layer too, nested
    nest_bot: dict[int, int]
    above: list[int]            # layer: frame borders that open before it
    below: list[int]            # layer: frame borders that close after it
    entered: set[int]           # groups a line enters from before their first layer
    left: set[int]              # groups a line leaves after their last layer


def _spans(layers: list[list[str]], segs, tree: _Tree | None) -> _Spans:
    if not tree:
        return _Spans({}, {}, {}, {}, [0] * len(layers), [0] * len(layers), set(), set())
    first: dict[int, int] = {}
    last: dict[int, int] = {}
    entered: set[int] = set()
    left: set[int] = set()
    chain = tree.chain
    for k, layer in enumerate(layers):
        for item in layer:
            for g in chain.get(item, ()):
                first.setdefault(g, k)
                last[g] = k
    for k, boundary in enumerate(segs):
        for u, l, _ in boundary:
            left.update(g for g in chain.get(u, ()) if last[g] == k)
            entered.update(g for g in chain.get(l, ()) if first[g] == k + 1)
    nest_top = {g: 0 for g in first}
    nest_bot = {g: 0 for g in first}
    for g in sorted(first, reverse=True):
        if len(tree.paths[g]) > 1:
            up = tree.paths[g][-2]
            if first[g] == first[up]:
                nest_top[up] = max(nest_top[up], nest_top[g] + 1)
            if last[g] == last[up]:
                nest_bot[up] = max(nest_bot[up], nest_bot[g] + 1)
    above = [0] * len(layers)
    below = [0] * len(layers)
    for g in first:
        above[first[g]] = max(above[first[g]], nest_top[g] + 1)
        below[last[g]] = max(below[last[g]], nest_bot[g] + 1)
    return _Spans(first, last, nest_top, nest_bot, above, below, entered, left)


def _loop_room(link: Link) -> int:
    """Columns a self-loop's run needs between the box and its far side."""
    return display_width(link.card_a) + display_width(link.card_b) + 4


def _self_loops(names: set[str], links: list[Link]) -> dict[str, list[int]]:
    loops: dict[str, list[int]] = {}
    for i, link in enumerate(links):
        if link.a == link.b and link.a in names:
            loops.setdefault(link.a, []).append(i)
    return loops


# ── top to bottom ─────────────────────────────────────────────────

def _layout_tb(sizes: dict[str, tuple[int, int]], links: list[Link], gap: int, tree: _Tree | None = None) -> Layout:
    names = list(sizes)
    layers, segs, chains = _build(names, links, tree)
    loops = _self_loops(set(names), links)
    sizes = dict(sizes)
    for node, idxs in loops.items():
        # Each loop leaves and comes back on rows of its own.
        w, h = sizes[node]
        sizes[node] = (w, max(h, 2 * len(idxs) + 1))
    asked = sizes
    wide: dict[tuple[str, str], int] = {}
    next_of = {layer[p]: layer[p + 1] for layer in layers for p in range(len(layer) - 1)}

    extra: dict[str, int] = {}
    for node, idxs in loops.items():
        # Loops sit to the right of their box, each label beyond its loop.
        far = max(_loop_room(links[i]) for i in idxs)
        extra[node] = far + max(display_width(links[i].label) + 3 for i in idxs) + 1

    reach = _spans(layers, segs, tree)

    def sep(left: str | None, right: str | None) -> int:
        base = gap if (left is None or left in sizes) and (right is None or right in sizes) else 2
        return max(base, extra.get(left, 0))

    for _attempt in range(3):
        sizes = _fit_ends(asked, segs, links, 0, wide)
        width_of = {item: (sizes[item][0] if item in sizes else 1) for layer in layers for item in layer}
        ports = _ports(sizes, layers, segs, links, width_of, 4, True, wide)
        x_of, frame_x, inner_w = _place_across(layers, width_of, sep, lambda item: extra.get(item, 0), tree, True)
        canvas_w = inner_w + 2 * MARGIN

        def col(item: str, link: int, face: str) -> int:
            if item not in sizes:
                return x_of[item]
            return x_of[item] + sizes[item][0] // 2 + ports.get((item, link, face), 0)

        geos: list[dict[int, tuple[int, int, str, str]]] = []
        tracks_of: list[dict[int, int]] = []
        for boundary in segs:
            geo = {i: (col(u, i, "next"), col(l, i, "prev"), u, l) for u, l, i in boundary}
            runs = {i: (min(g[0], g[1]), max(g[0], g[1])) for i, g in geo.items() if g[0] != g[1]}
            geos.append(geo)
            tracks_of.append(_assign_tracks(runs, {i: (g[0], g[1]) for i, g in geo.items()}))
        # A label must not cover the side of a frame standing in the gap.
        walls: list[list[int]] = [[] for _ in segs]
        for g, a in reach.first.items():
            for k in range(max(a - 1, 0), min(reach.last[g] + 1, len(segs))):
                walls[k] += frame_x[g]
        labels, upper_rows, lower_rows, need, wider = _place_labels(links, chains, geos, tracks_of, gap, walls)
        wider = {face: sp for face, sp in wider.items() if sp > wide.get(face, 0)}
        if not need and not wider:
            break
        for item, more in need.items():
            extra[item] = sep(item, next_of.get(item)) + more
        wide.update(wider)

    # Rows: a gap holds the label rows beside lines leaving the box above,
    # the jog tracks, then the label rows beside lines entering the box below.
    # Frame borders take rows of their own: those closing below a layer
    # come after the row under it, those opening above a layer before the
    # row over it, those two rows holding the cardinalities of lines out of
    # the frame; a blank row parts them from jogs and label rows.
    above, below = reach.above, reach.below
    layer_h = [max((sizes[it][1] for it in layer if it in sizes), default=1) for layer in layers]
    tops: list[int] = []
    first_track: list[int] = []
    first_lower: list[int] = []
    row = MARGIN + (above[0] if layers else 0)
    for k in range(len(layers)):
        tops.append(row)
        row += layer_h[k]
        if k < len(segs):
            n_tracks = max(tracks_of[k].values(), default=-1) + 1
            close = below[k] + (1 if below[k] and upper_rows[k] + n_tracks else 0)
            open_ = above[k + 1] + (1 if above[k + 1] and n_tracks + lower_rows[k] else 0)
            first_track.append(row + 1 + close + upper_rows[k])
            first_lower.append(row + 1 + close + upper_rows[k] + n_tracks)
            row += max(gap, upper_rows[k] + n_tracks + lower_rows[k] + 2 + close + open_)
            below[k] = close
    canvas_h = tops[-1] + layer_h[-1] + below[-1] + MARGIN if layers else 1
    frames = []
    for g, a in sorted(reach.first.items()):
        b = reach.last[g]
        top = tops[a] - 1 - reach.nest_top[g] - (g in reach.entered)
        bottom = tops[b] + layer_h[b] + reach.nest_bot[g] + (g in reach.left)
        frames.append(Frame(tree.groups[g].id, tree.groups[g].title, top, frame_x[g][0], bottom, frame_x[g][1]))

    positions: dict[str, tuple[int, int]] = {}
    for k, layer in enumerate(layers):
        for item in layer:
            if item in sizes:
                positions[item] = (x_of[item], tops[k] + (layer_h[k] - sizes[item][1]) // 2)

    layer_index = {item: k for k, layer in enumerate(layers) for item in layer}
    routes: list[Route | None] = [None] * len(links)
    for ch in chains:
        upper, lower = ch.items[0], ch.items[-1]
        start_row = positions[upper][1] + sizes[upper][1]
        end_row = positions[lower][1] - 1
        first = layer_index[upper]
        x0 = geos[first][ch.link][0]
        pts = [(start_row, x0)]
        for j in range(len(ch.items) - 1):
            k = first + j
            xt, xb, _, _ = geos[k][ch.link]
            if ch.link in tracks_of[k]:
                r = first_track[k] + tracks_of[k][ch.link]
                pts += [(r, xt), (r, xb)]
        label_at = None
        if ch.link in labels:
            where, k, r, c = labels[ch.link]
            if where == "run":
                r += first_track[k]
            elif where == "lower":
                r += first_lower[k]
            elif where == "upper":
                r += tops[k] + layer_h[k] + 1 + below[k]
            elif where == "start":
                r = tops[k] + layer_h[k]
            else:
                r = tops[k + 1] - 1
            label_at = (r, c)
        xl = pts[-1][1]
        pts.append((end_row, xl))
        upper_end = End(start_row, x0, "up")
        lower_end = End(end_row, xl, "down")
        upper_card = (start_row, x0 + 1)
        lower_card = (end_row, xl + 1)
        if ch.upper_is_a:
            routes[ch.link] = Route(pts, upper_end, lower_end, label_at, upper_card, lower_card)
        else:
            routes[ch.link] = Route(pts[::-1], lower_end, upper_end, label_at, lower_card, upper_card)

    for node, idxs in loops.items():
        x, y = positions[node]
        w, h = sizes[node]
        far = max(_loop_room(links[i]) for i in idxs)
        for j, i in enumerate(idxs):
            routes[i] = _side_loop(links[i], x, y, w, far, j)
        canvas_w = max(canvas_w, x + w + extra[node] + MARGIN)

    for r in routes:
        if r is None:
            continue
        canvas_w = max(canvas_w, max(c for _, c in r.points) + 1 + MARGIN)
    return Layout(positions, sizes, canvas_w, canvas_h, routes, frames)


def _place_labels(links, chains, geos, tracks_of, gap, walls):
    """Decide where each label goes in a TB layout.

    In order of preference: on one of the link's own jogs where no line
    crosses it; in a label row beside the line where it enters its lower
    box; in a label row beside the line where it leaves its upper box.
    A label row holds only the vertical lines passing through it, so a
    label fits there if none of them lies under it. Label rows are only
    added while the gap stays as tall as ``gap`` asks; past that a label
    first tries the gap's first or last row, beside the cardinalities.
    When nothing fits, the label goes beside the entering line anyway,
    and the line in the way is asked to move: a neighbouring box moves
    over, or the line's own box spreads its ends apart. Returns ({link:
    (where, boundary, row, col)}, upper row counts, lower row counts,
    {item: extra columns needed to its right}, {(item, face): spacing}).
    """
    upper: list[list[list[tuple[int, int]]]] = [[] for _ in geos]
    lower: list[list[list[tuple[int, int]]]] = [[] for _ in geos]
    edge_rows: dict[tuple[str, int], list[tuple[int, int]]] = {}
    placed: dict[int, tuple[str, int, int, int]] = {}
    need: dict[str, int] = {}
    wider: dict[tuple[str, str], int] = {}
    chain_of = {ch.link: ch for ch in chains}

    def card(k: int, j: int, at: int) -> str:
        """Cardinality text beside link j's line at the top (0) or bottom (1) of gap k."""
        ch, link = chain_of[j], links[j]
        _, _, u, l = geos[k][j]
        if at == 0:
            return (link.card_a if ch.upper_is_a else link.card_b) if u == ch.items[0] else ""
        return (link.card_b if ch.upper_is_a else link.card_a) if l == ch.items[-1] else ""

    def in_row(i: int, where: str, k: int, w: int, grow: bool):
        at = 1 if where == "lower" else 0
        own = geos[k][i][at]
        cols = [g[at] for j, g in geos[k].items() if j != i] + walls[k]
        rows = lower[k] if where == "lower" else upper[k]
        n_tracks = max(tracks_of[k].values(), default=-1) + 1
        room = grow or len(upper[k]) + len(lower[k]) < gap - 2 - n_tracks
        for start in (own + 2, own - w - 1):
            if start >= 0 and not any(start - 1 <= c <= start + w for c in cols):
                r = _fit_row(rows, start, start + w - 1, room)
                if r is not None:
                    return (where, k, r, start)
        return None

    def in_edge_row(i: int, where: str, k: int, w: int):
        at = 1 if where == "end" else 0
        taken = edge_rows.setdefault((where, k), [])
        spans = [(g[at], g[at] + display_width(card(k, j, at))) for j, g in geos[k].items() if j != i]
        spans += [(c, c) for c in walls[k]]
        own = geos[k][i][at]
        own_end = own + display_width(card(k, i, at))
        for start in (own_end + 2, own - w - 1):
            if start >= 0 and all(start + w < s or start - 1 > e for s, e in spans + taken):
                taken.append((start, start + w - 1))
                return (where, k, 0, start)
        return None

    for ch in chains:
        label = links[ch.link].label
        if not label:
            continue
        w = display_width(label)
        i = ch.link
        first = next(k for k, geo in enumerate(geos) if i in geo and geo[i][2] == ch.items[0])
        last = first + len(ch.items) - 2
        spot = None
        for k in range(last, first - 1, -1):
            if i in tracks_of[k]:
                c = _free_span_on_run(i, tracks_of[k], geos[k], w, walls[k])
                if c is not None:
                    spot = ("run", k, tracks_of[k][i], c)
                    break
        spot = (spot or in_row(i, "lower", last, w, False) or in_row(i, "upper", first, w, False)
                or in_edge_row(i, "start", first, w) or in_edge_row(i, "end", last, w)
                or in_row(i, "lower", last, w, True) or in_row(i, "upper", first, w, True))
        if spot is None:
            _, xb, top, owner = geos[last][i]
            blocking = [(g[1], g[3]) for j, g in geos[last].items() if j != i and xb < g[1] <= xb + w + 2]
            blocking += [(c, None) for c in walls[last] if xb < c <= xb + w + 2]
            if blocking:
                c, o = min(blocking, key=lambda b: (b[0], b[1] is None, b[1] or ""))
                if o != owner:
                    need[owner] = max(need.get(owner, 0), xb + w + 3 - c)
                else:
                    for face in ((owner, "prev"), (top, "next")):
                        wider[face] = max(wider.get(face, 0), w + 3)
            spot = ("lower", last, _fit_row(lower[last], xb + 2, xb + w + 1, True), xb + 2)
        placed[i] = spot
    return placed, [len(r) for r in upper], [len(r) for r in lower], need, wider


def _free_span_on_run(i, tracks, geo, w, walls) -> int | None:
    """First column where a label of width w fits on run i between its
    corners without covering a line or a frame side that crosses it, or None."""
    xt, xb, _, _ = geo[i]
    low, high = min(xt, xb), max(xt, xb)
    t = tracks[i]
    crossing = list(walls)
    for j, (xt_j, xb_j, _, _) in geo.items():
        if j == i:
            continue
        if j not in tracks or tracks[j] > t:
            crossing.append(xt_j)
        if j not in tracks or tracks[j] < t:
            crossing.append(xb_j)
    start = low + 2
    for c in sorted(crossing):
        if c < start - 1:
            continue
        if c <= start + w:
            start = c + 2
        else:
            break
    return start if start + w - 1 <= high - 2 else None


def _fit_row(rows: list[list[tuple[int, int]]], start: int, end: int, grow: bool) -> int | None:
    """Put a span in the first row it fits, adding a row only if ``grow``."""
    for r, spans in enumerate(rows):
        if all(end + 1 < s or start > e + 1 for s, e in spans):
            spans.append((start, end))
            return r
    if not grow:
        return None
    rows.append([(start, end)])
    return len(rows) - 1


def _side_loop(link: Link, x: int, y: int, w: int, reach: int, j: int) -> Route:
    """The j-th loop on a box's right side, out on row 2j and back on the
    row below; the first leaves from the top-right corner."""
    right = x + w - 1
    corner = right + reach
    out, back = y + 2 * j, y + 2 * j + 1
    pts = [(out, right if j == 0 else right + 1), (out, corner), (back, corner), (back, right + 1)]
    a = End(out, right + 1, "left")
    b = End(back, right + 1, "left")
    label_at = (back, corner + 2) if link.label else None
    return Route(pts, a, b, label_at, (out, right + 2), (back, right + 2))


def _under_spans(links: list[Link], idxs: list[int]) -> list[tuple[int, int]]:
    """(left, right) columns, from a box's left border, of each loop under
    it: side by side, each label after its loop and before the next."""
    spans = []
    left = 2
    for i in idxs:
        right = left + _loop_room(links[i])
        spans.append((left, right))
        left = right + 2 + (display_width(links[i].label) + 1 if links[i].label else 0)
    return spans


def _under_loop(link: Link, x: int, y: int, h: int, span: tuple[int, int]) -> Route:
    """A loop out of a box's bottom border and back into it."""
    bottom = y + h - 1
    left, right = x + span[0], x + span[1]
    low = bottom + 2
    pts = [(bottom + 1, left), (low, left), (low, right), (bottom + 1, right)]
    a = End(bottom + 1, left, "up")
    b = End(bottom + 1, right, "up")
    label_at = (low, right + 2) if link.label else None
    return Route(pts, a, b, label_at, (bottom + 1, left + 1),
                 (bottom + 1, right - display_width(link.card_b)))


# ── left to right ─────────────────────────────────────────────────

def _layout_lr(sizes: dict[str, tuple[int, int]], links: list[Link], gap: int, tree: _Tree | None = None) -> Layout:
    names = list(sizes)
    layers, segs, chains = _build(names, links, tree)

    sizes = _fit_ends(sizes, segs, links, 1)
    loops = _self_loops(set(names), links)
    spans = {node: _under_spans(links, idxs) for node, idxs in loops.items()}
    for node, node_spans in spans.items():
        w, h = sizes[node]
        sizes[node] = (max(w, node_spans[-1][1] + 3), h)
    height_of = {item: (sizes[item][1] if item in sizes else 1) for layer in layers for item in layer}
    ports = _ports(sizes, layers, segs, links, height_of, 2, False)
    chain_of = {ch.link: ch for ch in chains}

    # Rows: boxes stacked in each column, columns centred vertically.
    def sep(above: str | None, below: str | None) -> int:
        loop = 2 if above in loops else 0
        return loop + (gap if (above is None or above in sizes) and (below is None or below in sizes) else 1)

    y_of, frame_y, inner_h = _place_across(layers, height_of, sep, lambda item: 2 if item in loops else 0, tree, False)
    canvas_h = inner_h + 2 * MARGIN

    def row(item: str, link: int, face: str) -> int:
        if item not in sizes:
            return y_of[item]
        return y_of[item] + sizes[item][1] // 2 + ports.get((item, link, face), 0)

    # Columns: each gap holds the cardinality beside the box it leaves, the
    # jog tracks, then the label and cardinality on the line into the box.
    plans = []
    for k, boundary in enumerate(segs):
        runs: dict[int, tuple[int, int]] = {}
        geo: dict[int, tuple[int, int]] = {}
        lead = 2
        tail = 3
        for u, l, i in boundary:
            link = links[i]
            yl, yr = row(u, i, "next"), row(l, i, "prev")
            geo[i] = (yl, yr)
            if yl != yr:
                runs[i] = (min(yl, yr), max(yl, yr))
            near_u = link.card_a if chain_of[i].upper_is_a else link.card_b
            near_l = link.card_b if chain_of[i].upper_is_a else link.card_a
            if u in sizes:
                lead = max(lead, display_width(near_u) + 2)
            if l in sizes:
                body = display_width(link.label) + 2 if link.label and chain_of[i].items[-1] == l else 0
                tail = max(tail, body + display_width(near_l) + 3)
        tracks = _assign_tracks(runs, geo)
        n_tracks = max(tracks.values(), default=-1) + 1
        plans.append((geo, tracks, lead, n_tracks, tail))

    layer_w = [max((sizes[it][0] for it in layer if it in sizes), default=1) for layer in layers]
    # A loop label can run past its column; the gap's jogs start beyond it.
    spill = [0] * len(layers)
    for k, layer in enumerate(layers):
        over = 0
        for item in layer:
            for i, (_, right) in zip(loops.get(item, ()), spans.get(item, ())):
                if links[i].label:
                    end = (layer_w[k] - sizes[item][0]) // 2 + right + 1 + display_width(links[i].label)
                    over = max(over, end - (layer_w[k] - 1))
        spill[k] = over
        if over and k < len(plans):
            geo, tracks, lead, n_tracks, tail = plans[k]
            plans[k] = (geo, tracks, max(lead, over + 1), n_tracks, tail)
    # Frame borders take columns of their own, each a blank column away
    # from the boxes or frames it holds, and from the jogs: those closing
    # after a layer beyond the cardinalities beside it, those opening
    # before a layer before the labels and cardinalities on the lines into
    # it. A frame too narrow for its title widens its last layer.
    reach = _spans(layers, segs, tree)
    for _attempt in range(3):
        above = [2 * n for n in reach.above]
        below = [2 * n for n in reach.below]
        lefts: list[int] = []
        x = MARGIN + (above[0] if layers else 0)
        for k in range(len(layers)):
            lefts.append(x)
            if k < len(plans):
                _, _, lead, n_tracks, tail = plans[k]
                close = below[k] + (1 if below[k] and n_tracks else 0)
                open_ = above[k + 1] + (1 if above[k + 1] and n_tracks else 0)
                x += layer_w[k] + max(gap, lead + n_tracks + tail + close + open_)
                below[k] = close
            else:
                x += layer_w[k]
        frames = []
        short = False
        for g, a in sorted(reach.first.items()):
            b = reach.last[g]
            left = lefts[a] - 2 - 2 * reach.nest_top[g] - (plans[a - 1][4] if g in reach.entered else 0)
            right = (lefts[b] + layer_w[b] + 1 + 2 * reach.nest_bot[g]
                     + max(plans[b][2] if g in reach.left else 0, spill[b] + 1 if spill[b] else 0))
            frames.append(Frame(tree.groups[g].id, tree.groups[g].title, frame_y[g][0], left, frame_y[g][1], right))
            more = display_width(tree.groups[g].title) + 6 - (right - left + 1)
            if more > 0:
                layer_w[b] += more
                short = True
        if not short:
            break
    canvas_w = max([x + (below[-1] if layers else 0) + MARGIN] + [f.right + 1 + MARGIN for f in frames])

    positions: dict[str, tuple[int, int]] = {}
    for k, layer in enumerate(layers):
        for item in layer:
            if item in sizes:
                positions[item] = (lefts[k] + (layer_w[k] - sizes[item][0]) // 2, y_of[item])

    layer_index = {item: k for k, layer in enumerate(layers) for item in layer}
    routes: list[Route | None] = [None] * len(links)
    for ch in chains:
        upper, lower = ch.items[0], ch.items[-1]
        first = layer_index[upper]
        start_col = positions[upper][0] + sizes[upper][0]
        end_col = positions[lower][0] - 1
        y0 = plans[first][0][ch.link][0]
        pts = [(y0, start_col)]
        for j in range(len(ch.items) - 1):
            k = first + j
            geo, tracks, lead, _, _ = plans[k]
            yl, yr = geo[ch.link]
            if ch.link in tracks:
                c = lefts[k] + layer_w[k] + lead + below[k] + tracks[ch.link]
                pts += [(yl, c), (yr, c)]
        yl_last = pts[-1][0]
        pts.append((yl_last, end_col))
        link = links[ch.link]
        label_at = None
        near_l = link.card_b if ch.upper_is_a else link.card_a
        if link.label:
            w = display_width(link.label)
            seg_start = pts[-2][1] if len(pts) > 2 else start_col
            room_end = end_col - display_width(near_l) - 1
            label_at = (yl_last, max(seg_start + 2, room_end - w - 1))
        upper_end = End(y0, start_col, "left")
        lower_end = End(yl_last, end_col, "right")
        upper_card = _beside(upper_end, link.card_a if ch.upper_is_a else link.card_b)
        lower_card = _beside(lower_end, near_l)
        if ch.upper_is_a:
            routes[ch.link] = Route(pts, upper_end, lower_end, label_at, upper_card, lower_card)
        else:
            routes[ch.link] = Route(pts[::-1], lower_end, upper_end, label_at, lower_card, upper_card)

    for node, idxs in loops.items():
        x, y = positions[node]
        w, h = sizes[node]
        for i, span in zip(idxs, spans[node]):
            routes[i] = _under_loop(links[i], x, y, h, span)
            if links[i].label:
                canvas_w = max(canvas_w, routes[i].label_at[1] + display_width(links[i].label) + MARGIN)
        canvas_h = max(canvas_h, y + h + 2 + MARGIN)
    return Layout(positions, sizes, canvas_w, canvas_h, routes, frames)


# ── entry point and drawing ───────────────────────────────────────

def layout(
    sizes: dict[str, tuple[int, int]],
    links: list[Link],
    gap: int,
    direction: str = "TB",
    groups: list[Group] | None = None,
) -> Layout:
    """Place boxes of the given sizes and route the links between them.

    ``direction`` is TB, BT, LR or RL; BT and RL are TB and LR mirrored.
    Boxes can come back wider (TB) or taller (LR) than asked, to fit the
    lines on their faces; draw them at ``Layout.sizes``. Each group that
    holds a box comes back as a frame in ``Layout.frames``, parents first.
    """
    if not sizes:
        return Layout({}, {}, 1, 1, [None] * len(links))
    tree = _tree(groups, sizes) if groups else None
    # A link to a group is laid out as a link to the group's first box,
    # then cut where it reaches the group's frame.
    to_group: list[tuple[int, bool, str]] = []
    placed = links
    if tree:
        # Two groups with one id: a link names the first that holds a box,
        # the one whose frame comes first in Layout.frames.
        box_of: dict[int, str] = {}
        for item, chain in tree.chain.items():
            for g in chain:
                box_of.setdefault(g, item)
        first_box: dict[str, str] = {}
        for g in sorted(box_of):
            first_box.setdefault(tree.groups[g].id, box_of[g])
        placed = []
        for i, link in enumerate(links):
            ends = {}
            for at_b, name in ((False, link.a), (True, link.b)):
                if name not in sizes and name in first_box:
                    ends["b" if at_b else "a"] = first_box[name]
                    to_group.append((i, at_b, name))
            placed.append(replace(link, **ends) if ends else link)
    horizontal = direction in ("LR", "RL")
    result = (_layout_lr if horizontal else _layout_tb)(sizes, placed, gap, tree)
    if direction == "BT":
        _mirror(result, rows=True, links=placed)
    elif direction == "RL":
        _mirror(result, rows=False, links=placed)
    frame_of: dict[str, Frame] = {}
    for f in result.frames:
        frame_of.setdefault(f.id, f)
    for i, at_b, name in to_group:
        route = result.routes[i]
        if route is not None and name in frame_of:
            _cut_at_frame(route, frame_of[name], at_b, links[i], result)
    return result


def _label_on(pts: list[tuple[int, int]], w: int, lay: Layout) -> tuple[int, int]:
    """Where a label goes on a polyline: on its longest stretch that leaves
    it clear of boxes and frame borders, along a stretch that runs
    sideways, beside one that runs up or down."""
    def clear(r: int, c: int) -> bool:
        for f in lay.frames:
            if f.top <= r <= f.bottom and c <= f.right and f.left <= c + w - 1:
                if r in (f.top, f.bottom) or f.left >= c or f.right <= c + w - 1:
                    return False
        return not any(y <= r < y + lay.sizes[n][1] and x <= c + w - 1 and c < x + lay.sizes[n][0]
                       for n, (x, y) in lay.positions.items())

    spots = []
    for (r0, c0), (r1, c1) in sorted(zip(pts, pts[1:]), key=lambda s: -abs(s[0][0] - s[1][0]) - abs(s[0][1] - s[1][1])):
        if r0 == r1:
            spots.append((r0, (c0 + c1) // 2 - w // 2))
        else:
            spots += [((r0 + r1) // 2, c0 + 2), ((r0 + r1) // 2, c0 - w - 1)]
    return next((at for at in spots if clear(*at)), spots[0])


def _cut_at_frame(route: Route, frame: Frame, at_b: bool, link: Link, lay: Layout) -> None:
    """End a route where it first reaches ``frame`` from its other end,
    unless that end is inside the frame already; its label moves onto
    what remains of the route."""
    card = link.card_b if at_b else link.card_a
    pts = route.points if at_b else route.points[::-1]

    def inside(r: int, c: int) -> bool:
        return frame.top <= r <= frame.bottom and frame.left <= c <= frame.right

    if inside(*pts[0]):
        return
    for j in range(1, len(pts)):
        (r0, c0), (r1, c1) = pts[j - 1], pts[j]
        dr, dc = (r1 > r0) - (r1 < r0), (c1 > c0) - (c1 < c0)
        r, c = r0, c0
        while (r, c) != (r1, c1):
            if inside(r + dr, c + dc):
                kept = pts[:j] if (r, c) == (r0, c0) else pts[:j] + [(r, c)]
                toward = {(1, 0): "down", (-1, 0): "up", (0, 1): "right", (0, -1): "left"}[(dr, dc)]
                end = End(r, c, toward)
                at = _beside(end, card) if toward in ("left", "right") else (r, c + 1)
                if len(kept) == 1:
                    kept = kept * 2
                if at_b:
                    route.points, route.b, route.card_b_at = kept, end, at
                else:
                    route.points, route.a, route.card_a_at = kept[::-1], end, at
                if route.label_at is not None:
                    route.label_at = _label_on(kept, display_width(link.label), lay)
                return
            r, c = r + dr, c + dc


_FLIP = {"up": "down", "down": "up", "left": "right", "right": "left"}


def _mirror(lay: Layout, rows: bool, links: list[Link]) -> None:
    span = lay.height if rows else lay.width

    def m(r: int, c: int) -> tuple[int, int]:
        return (span - 1 - r, c) if rows else (r, span - 1 - c)

    for name, (x, y) in lay.positions.items():
        w, h = lay.sizes[name]
        lay.positions[name] = (x, span - y - h) if rows else (span - x - w, y)
    for f in lay.frames:
        if rows:
            f.top, f.bottom = span - 1 - f.bottom, span - 1 - f.top
        else:
            f.left, f.right = span - 1 - f.right, span - 1 - f.left
    for link, r in zip(links, lay.routes):
        if r is None:
            continue
        r.points = [m(*p) for p in r.points]
        for end in (r.a, r.b):
            end.row, end.col = m(end.row, end.col)
            if (rows and end.toward in ("up", "down")) or (not rows and end.toward in ("left", "right")):
                end.toward = _FLIP[end.toward]

        def text(at, s):
            if at is None:
                return None
            if rows:
                return (span - 1 - at[0], at[1])
            return (at[0], span - at[1] - display_width(s))

        r.label_at = text(r.label_at, link.label)
        if rows:
            r.card_a_at, r.card_b_at = text(r.card_a_at, link.card_a), text(r.card_b_at, link.card_b)
        else:
            # A cardinality on a horizontal line sits just inside its end;
            # mirrored it must still start next to that end.
            r.card_a_at = _beside(r.a, link.card_a) if r.a.toward in ("left", "right") else text(r.card_a_at, link.card_a)
            r.card_b_at = _beside(r.b, link.card_b) if r.b.toward in ("left", "right") else text(r.card_b_at, link.card_b)


def _beside(end: End, text: str) -> tuple[int, int]:
    if end.toward == "left":       # the box is to the left: text starts right of the end
        return (end.row, end.col + 1)
    return (end.row, end.col - display_width(text))


def put_label(canvas, at: tuple[int, int], text: str) -> None:
    """Write a label or cardinality; its spaces clear any line under them,
    so a label on a line reads ``─tracks loans─``."""
    row, col = at
    offset = 0
    for ch in text:
        if ch == " ":
            canvas.blank(row, col + offset)
        offset += display_width(ch)
    canvas.put_text(row, col, text, style="edge_label", grow=True)


def attach_end(canvas, route: Route, end: End, cs) -> None:
    """Join a line that stops beside a box to the box's border with a tee.

    Only a self-loop needs this: its ends stop next to the border, which
    is drawn later and would otherwise just touch the line.
    """
    first, last = route.points[0], route.points[-1]
    if (end.row, end.col) not in (first, last):
        return
    row, col, tee = {
        "left": (end.row, end.col - 1, cs.tee_right),
        "right": (end.row, end.col + 1, cs.tee_left),
        "up": (end.row - 1, end.col, cs.tee_down),
        "down": (end.row + 1, end.col, cs.tee_up),
    }[end.toward]
    canvas.put(row, col, tee)


_DIRS = {(-1, 0): 1, (1, 0): 2, (0, -1): 4, (0, 1): 8}  # up, down, left, right
_CORNER = {2 | 8: "┌", 2 | 4: "┐", 1 | 8: "└", 1 | 4: "┘"}


def draw_route(canvas, route: Route, h_char: str, v_char: str, corner_char: str | None, style: str = "edge") -> None:
    """Draw a route's polyline. ``corner_char`` replaces every bend (ASCII);
    None draws box-drawing corners that merge with lines they meet."""
    pts = route.points
    max_c = max(c for _, c in pts)
    max_r = max(r for r, _ in pts)
    if max_c >= canvas.width or max_r >= canvas.height:
        canvas.resize(max(canvas.width, max_c + 1), max(canvas.height, max_r + 1))
    bends = set()
    for j in range(1, len(pts) - 1):
        (r0, c0), (r1, c1), (r2, c2) = pts[j - 1], pts[j], pts[j + 1]
        if (r0 == r1 == r2) or (c0 == c1 == c2):
            continue
        bends.add(j)
    put = canvas.put
    for j in range(len(pts) - 1):
        (r1, c1), (r2, c2) = pts[j], pts[j + 1]
        if (r1, c1) == (r2, c2):
            continue
        # Bends are drawn last, as corners.
        vertical = c1 == c2
        start, stop = (r1, r2) if vertical else (c1, c2)
        step = 1 if stop > start else -1
        if j in bends:
            start += step
        if j + 1 not in bends:
            stop += step
        if vertical:
            for r in range(start, stop, step):
                put(r, c1, v_char, style=style)
        else:
            for c in range(start, stop, step):
                put(r1, c, h_char, style=style)
    for j in bends:
        (r0, c0), (r1, c1), (r2, c2) = pts[j - 1], pts[j], pts[j + 1]
        d = 0
        for (ra, ca) in ((r0, c0), (r2, c2)):
            dr = (ra > r1) - (ra < r1)
            dc = (ca > c1) - (ca < c1)
            d |= _DIRS[(dr, dc)]
        if corner_char is not None:
            canvas.put(r1, c1, corner_char, merge=False, style=style)
        else:
            canvas.put(r1, c1, _CORNER[d], style=style)


def draw_frames(canvas, frames: list[Frame], cs) -> None:
    """Draw each frame's border; lines drawn later cross it."""
    for f in frames:
        canvas.resize(max(canvas.width, f.right + 1), max(canvas.height, f.bottom + 1))
        for c in range(f.left + 1, f.right):
            canvas.put(f.top, c, cs.sg_horizontal, style="subgraph")
            canvas.put(f.bottom, c, cs.sg_horizontal, style="subgraph")
        for r in range(f.top + 1, f.bottom):
            canvas.put(r, f.left, cs.sg_vertical, style="subgraph")
            canvas.put(r, f.right, cs.sg_vertical, style="subgraph")
        canvas.put(f.top, f.left, cs.sg_top_left, style="subgraph")
        canvas.put(f.top, f.right, cs.sg_top_right, style="subgraph")
        canvas.put(f.bottom, f.left, cs.sg_bottom_left, style="subgraph")
        canvas.put(f.bottom, f.right, cs.sg_bottom_right, style="subgraph")


def put_frame_titles(canvas, frames: list[Frame], cs) -> None:
    """Write each frame's title into its top border, on a stretch no line
    crosses, with a border cell on each side where there is room."""
    for f in frames:
        w = display_width(f.title)

        def plain(start: int, stop: int) -> bool:
            return all(canvas.get(f.top, c) == cs.sg_horizontal for c in range(start, stop))

        at = next((c for c in (f.left + 3, *range(f.left + 2, f.right - w)) if plain(c - 1, c + w + 1)), None)
        if at is None:
            at = next((c for c in range(f.left + 1, f.right - w + 1) if plain(c, c + w)), f.left + 3)
        canvas.put_text(f.top, at, f.title, style="subgraph_label", overwrite_spaces=True)
