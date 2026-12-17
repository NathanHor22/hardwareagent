"""A small two-layer grid router for Sunday's boards. Standard library only.

Sunday's own router, written for this plugin. It is not KiCad's router and not a copy of anyone's. The board is a
grid of 0.25 mm cells on two copper layers, F.Cu (top) and B.Cu (bottom). Each net is joined pad by pad with an A*
search: from every cell the net already holds to the nearest pad it still needs. A step costs 1, a turn 0.5, a step
against the layer's preferred direction (top runs left-right, bottom runs up-down) 0.3 more, and a via 12. Power and
ground nets are routed first, then the rest, shortest first. A net that cannot be finished is reported as unrouted,
with the pads it could not reach; it is never hidden. When some nets fail, the router tries again once with the failed
nets first.

Clearance. Every cell keeps the net that owns the copper near it. A cell is open to a net when no other net's copper
lies within the net's half track width plus the clearance plus a small margin (0.03 mm, enough that a straight step
between two open cells cannot pass closer). Vias have their own grid with the via's radius. Pads, tracks and vias claim
the cells round them for their own net; the board edge, keep-outs and parts' bodies (on the layers they cover) block
cells for every net. The final check in pcb_checks.py measures the real shapes again; the grid is only how the route
is found.
"""
from __future__ import annotations

import heapq
import math

GRID = 0.25
MARGIN = 0.03
VIA_COST, TURN_COST, AGAINST_COST = 12.0, 0.5, 0.3
LAYERS = ("F.Cu", "B.Cu")
FREE, BLOCKED, SHARED = 0, -2, -1
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def _rect_distance(px, py, rect):
    x0, y0, x1, y1 = rect
    dx = max(x0 - px, 0.0, px - x1)
    dy = max(y0 - py, 0.0, py - y1)
    return math.hypot(dx, dy)


def _segment_distance(px, py, a, b):
    ax, ay = a
    bx, by = b
    vx, vy = bx - ax, by - ay
    length = vx * vx + vy * vy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / length))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


class Board:
    """The routing grid. Coordinates are board millimetres (KiCad's frame: x right, y down)."""

    def __init__(self, outline, rules, classes):
        """outline (x0, y0, x1, y1). rules: clearance, edge_clearance, via_diameter, via_drill. classes: half widths of
        everything that will be routed or placed: each track width / 2, and the via radius."""
        self.x0, self.y0, self.x1, self.y1 = outline
        self.rules = rules
        self.nx = int(math.floor((self.x1 - self.x0) / GRID)) + 1
        self.ny = int(math.floor((self.y1 - self.y0) / GRID)) + 1
        self.classes = sorted(set(round(h, 4) for h in classes))
        size = self.nx * self.ny
        # owner[layer][class] -> list of ints: FREE, BLOCKED, SHARED or a net number
        self.owner = [{h: [FREE] * size for h in self.classes} for _ in LAYERS]
        self.terminals = {}      # net -> {(layer, index)}
        self.pad_cells = {}      # (ref, pad) -> {(layer, index)}

    def point(self, index):
        return self.x0 + (index % self.nx) * GRID, self.y0 + (index // self.nx) * GRID

    def _cells_near(self, box, reach):
        x0, y0, x1, y1 = box
        i0 = max(0, int(math.floor((x0 - reach - self.x0) / GRID)))
        i1 = min(self.nx - 1, int(math.ceil((x1 + reach - self.x0) / GRID)))
        j0 = max(0, int(math.floor((y0 - reach - self.y0) / GRID)))
        j1 = min(self.ny - 1, int(math.ceil((y1 + reach - self.y0) / GRID)))
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                yield j * self.nx + i, self.x0 + i * GRID, self.y0 + j * GRID

    def _claim(self, layer, h, index, net):
        row = self.owner[layer][h]
        v = row[index]
        if v == FREE:
            row[index] = net
        elif v != net and v != BLOCKED:
            row[index] = SHARED

    def claim_shape(self, net, layers, box, distance, half_copper):
        """Claim every cell whose centre is closer than (half_copper + clearance + class half width + margin) to the
        shape. distance(px, py) gives the distance to the copper's centre line or outline; box bounds the shape."""
        c = self.rules["clearance"]
        for layer in layers:
            for h in self.classes:
                reach = half_copper + c + h + MARGIN
                for index, px, py in self._cells_near(box, reach):
                    if distance(px, py) < reach:
                        self._claim(layer, h, index, net)

    def block(self, layers, rect, classes=None, keep=None):
        """Block cells inside rect (grown by each class's half width) for every net, except cells keep() allows."""
        for layer in layers:
            for h in (classes or self.classes):
                row = self.owner[layer][h]
                for index, px, py in self._cells_near(rect, h):
                    if _rect_distance(px, py, rect) < h + MARGIN and not (keep and keep(layer, index)):
                        row[index] = BLOCKED

    def block_edges(self):
        edge = self.rules["edge_clearance"]
        for layer in range(len(LAYERS)):
            for h in self.classes:
                row = self.owner[layer][h]
                limit = edge + h + MARGIN
                for j in range(self.ny):
                    for i in range(self.nx):
                        px, py = self.x0 + i * GRID, self.y0 + j * GRID
                        if min(px - self.x0, self.x1 - px, py - self.y0, self.y1 - py) < limit:
                            row[j * self.nx + i] = BLOCKED

    def add_pad(self, net, key, pad):
        """pad: at (board), size, shape rect or circle, layers (indexes). Claims its cells and records its terminals."""
        (cx, cy), (w, hgt) = pad["at"], pad["size"]
        rect = (cx - w / 2, cy - hgt / 2, cx + w / 2, cy + hgt / 2)
        if pad["shape"] == "circle":
            r = w / 2
            self.claim_shape(net, pad["layers"], rect, lambda px, py: max(0.0, math.hypot(px - cx, py - cy) - r), 0.0)
        else:
            self.claim_shape(net, pad["layers"], rect, lambda px, py: _rect_distance(px, py, rect), 0.0)
        if not net:
            return
        cells = set()
        for layer in pad["layers"]:
            for index, px, py in self._cells_near(rect, 0):
                inside = (math.hypot(px - cx, py - cy) <= w / 2 - 0.05 if pad["shape"] == "circle"
                          else _rect_distance(px, py, rect) == 0)
                if inside:
                    cells.add((layer, index))
        self.pad_cells[key] = cells
        self.terminals.setdefault(net, set()).update(cells)

    def add_track(self, net, layer, a, b, width):
        box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        self.claim_shape(net, [layer], box, lambda px, py: _segment_distance(px, py, a, b), width / 2)

    def add_via(self, net, at, diameter):
        r = diameter / 2
        box = (at[0] - r, at[1] - r, at[0] + r, at[1] + r)
        self.claim_shape(net, [0, 1], box, lambda px, py: max(0.0, math.hypot(px - at[0], py - at[1]) - r), 0.0)

    def open_for(self, net, layer, h, index):
        v = self.owner[layer][h][index]
        return v == FREE or v == net

    def route(self, net, pads, width, via_diameter):
        """Join every pad of one net. pads: list of keys into pad_cells. Returns (segments, vias, unreached keys)."""
        h, hv = round(width / 2, 4), round(via_diameter / 2, 4)
        tree = set(self.pad_cells[pads[0]])
        left = [key for key in pads[1:]]
        segments, vias = [], []
        while left:
            targets = {}
            for key in left:
                for cell in self.pad_cells[key]:
                    if self.open_for(net, cell[0], h, cell[1]):
                        targets[cell] = key
            starts = [cell for cell in tree if self.open_for(net, cell[0], h, cell[1])]
            path = self._search(net, starts, targets, h, hv)
            if path is None:
                break
            reached = targets[path[-1]]
            new_segments, new_vias = self._to_copper(path)
            for layer, a, b in new_segments:
                self.add_track(net, layer, a, b, width)
                segments.append((LAYERS[layer], a, b, width))
            for at in new_vias:
                self.add_via(net, at, via_diameter)
                vias.append(at)
            tree.update(path)
            tree.update(self.pad_cells[reached])
            left.remove(reached)
        return segments, vias, left

    def _search(self, net, starts, targets, h, hv):
        if not starts or not targets:
            return None
        nx = self.nx
        goals = [(index % nx, index // nx) for _, index in targets]
        gx0, gx1 = min(g[0] for g in goals), max(g[0] for g in goals)
        gy0, gy1 = min(g[1] for g in goals), max(g[1] for g in goals)

        def guess(index):
            i, j = index % nx, index // nx
            return max(gx0 - i, 0, i - gx1) + max(gy0 - j, 0, j - gy1)

        best, came, heap, tick = {}, {}, [], 0
        for layer, index in starts:
            state = (layer, index, -1)
            best[state] = 0.0
            heap.append((guess(index), 0.0, tick, state))
            tick += 1
        heapq.heapify(heap)
        own = self.owner
        while heap:
            _, cost, _, state = heapq.heappop(heap)
            if cost > best.get(state, math.inf):
                continue
            layer, index, d = state
            if (layer, index) in targets and cost > 0:
                path = [(layer, index)]
                while state in came:
                    state = came[state]
                    if (state[0], state[1]) != path[-1]:
                        path.append((state[0], state[1]))
                return path[::-1]
            i, j = index % nx, index // nx
            row = own[layer][h]
            for k, (di, dj) in enumerate(DIRS):
                ni, nj = i + di, j + dj
                if not (0 <= ni < nx and 0 <= nj < self.ny):
                    continue
                nindex = nj * nx + ni
                v = row[nindex]
                if v != FREE and v != net:
                    continue
                step = 1.0 + (TURN_COST if d not in (-1, k) else 0.0)
                if (layer == 0 and dj) or (layer == 1 and di):
                    step += AGAINST_COST
                nstate = (layer, nindex, k)
                ncost = cost + step
                if ncost < best.get(nstate, math.inf):
                    best[nstate] = ncost
                    came[nstate] = state
                    tick += 1
                    heapq.heappush(heap, (ncost + guess(nindex), ncost, tick, nstate))
            other = 1 - layer
            if (own[0][hv][index] in (FREE, net) and own[1][hv][index] in (FREE, net)
                    and own[other][h][index] in (FREE, net)):
                nstate = (other, index, -1)
                ncost = cost + VIA_COST
                if ncost < best.get(nstate, math.inf):
                    best[nstate] = ncost
                    came[nstate] = state
                    tick += 1
                    heapq.heappush(heap, (ncost + guess(index), ncost, tick, nstate))
        return None

    def _to_copper(self, path):
        """Cells to straight segments per layer, and a via wherever the layer changes."""
        segments, vias = [], []
        run = [path[0]]
        for cell in path[1:]:
            if cell[0] != run[-1][0]:
                vias.append(self.point(cell[1]))
                segments += self._runs(run)
                run = [cell]
            else:
                run.append(cell)
        segments += self._runs(run)
        return segments, vias

    def _runs(self, cells):
        if len(cells) < 2:
            return []
        layer = cells[0][0]
        points = [self.point(index) for _, index in cells]
        out, start = [], points[0]
        for a, b, c in zip(points, points[1:], points[2:]):
            if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) != 0:
                out.append((layer, _round(start), _round(b)))
                start = b
        out.append((layer, _round(start), _round(points[-1])))
        return out


def _round(p):
    return (round(p[0], 4), round(p[1], 4))


def route_board(outline, rules, footprints, nets, order):
    """Route every net. footprints: {ref: {pads: [{number, net, at, size, shape, layers}], blocks: [...]}} in board
    coordinates. nets: {name: {"number": int, "width": mm, "pads": [(ref, pad)]}}. order: net names, first routed first.

    Returns {"segments": [...], "vias": [...], "routed": [...], "unrouted": {net: [pads not reached]}, "passes": n}."""
    via_d = rules["via_diameter"]
    widths = sorted({nets[n]["width"] for n in nets})
    classes = [w / 2 for w in widths] + [via_d / 2]

    def attempt(sequence):
        board = Board(outline, rules, classes)
        board.block_edges()
        lone = 100000   # a pad on no net still keeps every net's copper clear of it: each gets a number of its own
        for ref, fp in footprints.items():
            for pad in fp["pads"]:
                if pad.get("net") in nets:
                    number = nets[pad["net"]]["number"]
                else:
                    lone += 1
                    number = lone
                board.add_pad(number, (ref, pad["number"]), pad)
            for blocked in fp.get("blocks", []):
                allowed = set()
                for net_name in blocked.get("allow_nets", []):
                    if net_name in nets:
                        for key in nets[net_name]["pads"]:
                            if key[0] == ref:
                                allowed |= board.pad_cells.get(key, set())
                board.block(blocked["layers"], blocked["rect"], keep=(lambda layer, index, a=allowed: (layer, index) in a))
        segments, vias, routed, unrouted = [], [], [], {}
        for name in sequence:
            net = nets[name]
            if len(net["pads"]) < 2:
                routed.append(name)
                continue
            got, holes, missed = board.route(net["number"], list(net["pads"]), net["width"], via_d)
            segments += [{"net": name, "layer": layer, "start": a, "end": b, "width": w} for layer, a, b, w in got]
            vias += [{"net": name, "at": _round(at), "diameter": via_d, "drill": rules["via_drill"]} for at in holes]
            if missed:
                unrouted[name] = [f"{ref}:{pad}" for ref, pad in missed]
            else:
                routed.append(name)
        return {"segments": segments, "vias": vias, "routed": routed, "unrouted": unrouted}

    result = attempt(order)
    passes = 1
    if result["unrouted"]:
        first = [n for n in order if n in result["unrouted"]]
        again = attempt(first + [n for n in order if n not in result["unrouted"]])
        passes = 2
        if len(again["unrouted"]) < len(result["unrouted"]):
            result = again
    result["passes"] = passes
    return result
