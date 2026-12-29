"""Associate painted PDF rules and backgrounds with native table cells."""
from collections import defaultdict
from itertools import chain

from pdfplumber.utils import curve_to_edges


class TableInk:
    def __init__(self, page, bounds, color):
        self.rules = defaultdict(list)
        self.fills = []
        # pdfplumber drops paint properties when it splits a compound path.
        stroked = ({**path, **edge} for path in page.curves if path.get("stroke")
                   for edge in curve_to_edges(path))
        for obj in chain(page.edges, stroked):
            if (not obj.get("stroke") or obj.get("orientation") not in ("h", "v")
                    or min(obj["width"], obj["height"]) >= .5):
                continue
            x, y, r, d = bounds((obj["x0"], obj["top"], obj["x1"], obj["bottom"]))
            ink = color(obj.get("stroking_color"))
            width = obj.get("linewidth") or .5
            if obj["orientation"] == "h":
                self._rule("h", y, x, r, width, ink)
            else:
                self._rule("v", x, y, d, width, ink)
        for obj in page.rects:
            if not obj.get("fill"):
                continue
            x, y, r, d = bounds((obj["x0"], obj["top"], obj["x1"], obj["bottom"]))
            if r <= x or d <= y:
                continue
            ink = color(obj.get("non_stroking_color"))
            # Office exports many rules as narrow filled strips without a stroke.
            if min(r-x, d-y) > 3:
                self.fills.append((x, y, r, d, ink))
            elif r-x > d-y:
                self._rule("h", (y+d)/2, x, r, d-y, ink)
            else:
                self._rule("v", (x+r)/2, y, d, r-x, ink)

    def _rule(self, axis, pos, start, end, width, ink):
        if end-start >= 3:
            self.rules[axis, round(pos)].append((pos, start, end, width, ink))

    def _near(self, axis, lo, hi):
        for slot in range(round(lo), round(hi)+1):
            for rule in self.rules.get((axis, slot), ()):
                if lo <= rule[0] <= hi:
                    yield rule

    def cell(self, box):
        x, y, r, d = box
        borders = {}
        for name, axis, pos, start, end in (
                ("top", "h", y, x, r), ("bottom", "h", d, x, r),
                ("left", "v", x, y, d), ("right", "v", r, y, d)):
            coverage = defaultdict(float)
            for _, a, b, width, ink in self._near(axis, pos-2, pos+2):
                # A single merged cell can span several contiguous strokes.
                coverage[round(width, 2), ink] += max(0, min(b, end)-max(a, start))
            if coverage:
                best = max(coverage, key=coverage.get)
                if coverage[best] >= .4*(end-start):
                    borders[name] = best
        style = {"borders": borders}
        # Require most of the cell to be covered. A small text highlight is
        # not a background. Later rectangles paint over earlier ones.
        for a, b, c, e, ink in reversed(self.fills):
            if min(r, c)-max(x, a) >= .85*(r-x) and min(d, e)-max(y, b) >= .8*(d-y):
                style["fill"] = ink
                break
        return style

    def horizontal_grid(self, rows):
        """Infer virtual cells only when the outer rules and header agree."""
        x = min(line["bbox"][0] for row in rows for line in row)
        r = max(line["bbox"][2] for row in rows for line in row)
        tops = [min(line["bbox"][1] for line in row) for row in rows]
        ends = [max(line["bbox"][3] for line in row) for row in rows]
        gap = min(36, tops[1]-tops[0])
        if gap <= 0 or any(a >= b for a, b in zip(ends, tops[1:])):
            return []

        def spanning(low, high):
            return [rule for rule in self._near("h", low, high)
                    if x-2*gap <= rule[1] <= x+2 and r-2 <= rule[2] <= r+2*gap]

        head = spanning(ends[0], tops[1])
        top = spanning(tops[0]-gap, tops[0])
        bottom = spanning(ends[-1], ends[-1]+gap)
        if not (head and top and bottom):
            return []
        y, left, right, *_ = top[-1]
        if any(abs(a-left) > 3 or abs(b-right) > 3 for _, a, b, *_ in (head[0], bottom[0])):
            return []
        xs = [left]
        for j in range(1, len(rows[0])):
            a = max(row[j-1]["bbox"][2] for row in rows)
            b = min(row[j]["bbox"][0] for row in rows)
            if a >= b:
                return []
            xs.append((a+b)/2)
        xs.append(right)
        ys = [y, head[0][0]]
        for low, high in zip(ends[1:-1], tops[2:]):
            rules = spanning(low, high)
            ys.append(rules[0][0] if rules else (low+high)/2)
        ys.append(bottom[0][0])
        return [(a, b, c, e) for b, e in zip(ys, ys[1:]) for a, c in zip(xs, xs[1:])]
