"""Fastest maze shortest-path solver (pure Python 3.13 stdlib).

Reads the single input file in MAKEFUN_INPUT_DIR (fallback /input),
which holds one or more mazes separated by exactly one empty line, and
writes one answer per maze (shortest 4-directional move count, or -1)
to the same-named .out file in MAKEFUN_OUTPUT_DIR (fallback /output).

Two exact bidirectional BFS engines, chosen per maze:

* Bit-parallel BFS: the whole grid is one Python int (one bit per
  byte of the maze text, newline bytes acting as the wall column that
  stops left/right wrap).  Expanding a frontier level is a handful of
  big-int shifts/ors/ands, so a level costs O(cells/wordsize) in C
  regardless of frontier size.  This wins when the frontier is dense
  (open grids, sparse random walls, pillars, rooms).

* Cell BFS: bidirectional, always expanding the smaller frontier,
  over a padded grid whose bytes are rewritten in place as visited
  markers (1 = from S, 2 = from E).  This wins when the frontier is
  narrow (perfect mazes, serpentines, dense/no-path components),
  where the path can be tens of thousands of moves and a bit-parallel
  level per move would be far too slow.

Both engines expand whole BFS levels.  Meeting detection is exact:
before an expansion the two visited sets are disjoint, so the true
distance L satisfies L > da + db (frontier depths); a neighbour cell
belonging to the other side therefore proves L == da + db + 1, and
that cell must lie in the other side's current frontier.

The bit engine additionally checkpoints after 48 and 128 expansions:
if the combined frontier is still tiny, the maze is corridor-like
and the search restarts with the cell engine (bounded wasted work).
"""

import os

# Translate maze bytes to ASCII bits for int(..., 2): open cells
# ('.', 'S', 'E') become '1'; walls and newlines become '0'.  The
# first byte is the most significant bit, so cell i is bit M-1-i and
# the four neighbours are shifts by 1 and by the row stride.
_BITS = bytes(49 if i in b".SE" else 48 for i in range(256))


def solve_bit(maze, stride, s, e):
    """Bit-parallel bidirectional BFS.

    Returns the distance, -1 for no path, or None to ask the caller
    to restart with the cell engine (frontier stayed corridor-narrow).
    """
    m = len(maze)
    avail = int(maze.translate(_BITS), 2)
    fa = 1 << (m - 1 - s)
    fb = 1 << (m - 1 - e)
    avail ^= fa ^ fb  # open cells visited by neither side
    da = db = 0
    st = stride
    while True:
        neigh = (fa << 1) | (fa >> 1) | (fa << st) | (fa >> st)
        if neigh & fb:
            return da + db + 1
        new = neigh & avail
        if not new:
            return -1
        avail ^= new
        fa = new
        da += 1
        neigh = (fb << 1) | (fb >> 1) | (fb << st) | (fb >> st)
        if neigh & fa:
            return da + db + 1
        new = neigh & avail
        if not new:
            return -1
        avail ^= new
        fb = new
        db += 1
        if da == 24 or da == 64:
            # Corridor check: a dense frontier has grown to dozens of
            # cells per side by now; a serpentine/perfect-maze frontier
            # is still a handful, and its path may be 10-40x Manhattan.
            frontier = fa.bit_count() + fb.bit_count()
            if frontier < (11 if da == 24 else 32):
                return None


def solve_cell(maze, stride, s, e, use_list):
    """Bidirectional BFS expanding the smaller frontier, level by level.

    The grid keeps its text layout (stride = C+1, newline = wall
    column) with one padding wall row top and bottom, so neighbour
    indices u-1, u+1, u-stride, u+stride are always in range and
    never wrap.  Visited cells are overwritten with marker 1 (from S)
    or 2 (from E); '.' (46) is the only unvisited open value.
    """
    raw = b"#" * stride + maze + b"#" * stride
    g = list(raw) if use_list else bytearray(raw)
    s += stride
    e += stride
    g[s] = 1
    g[e] = 2
    st = stride
    fa = [s]
    fb = [e]
    da = db = 0
    while True:
        if len(fa) <= len(fb):
            nxt = []
            ap = nxt.append
            for u in fa:
                v = u - 1
                c = g[v]
                if c == 46:
                    g[v] = 1
                    ap(v)
                elif c == 2:
                    return da + db + 1
                v = u + 1
                c = g[v]
                if c == 46:
                    g[v] = 1
                    ap(v)
                elif c == 2:
                    return da + db + 1
                v = u - st
                c = g[v]
                if c == 46:
                    g[v] = 1
                    ap(v)
                elif c == 2:
                    return da + db + 1
                v = u + st
                c = g[v]
                if c == 46:
                    g[v] = 1
                    ap(v)
                elif c == 2:
                    return da + db + 1
            if not nxt:
                return -1
            fa = nxt
            da += 1
        else:
            nxt = []
            ap = nxt.append
            for u in fb:
                v = u - 1
                c = g[v]
                if c == 46:
                    g[v] = 2
                    ap(v)
                elif c == 1:
                    return da + db + 1
                v = u + 1
                c = g[v]
                if c == 46:
                    g[v] = 2
                    ap(v)
                elif c == 1:
                    return da + db + 1
                v = u - st
                c = g[v]
                if c == 46:
                    g[v] = 2
                    ap(v)
                elif c == 1:
                    return da + db + 1
                v = u + st
                c = g[v]
                if c == 46:
                    g[v] = 2
                    ap(v)
                elif c == 1:
                    return da + db + 1
            if not nxt:
                return -1
            fb = nxt
            db += 1


def solve_maze(maze):
    """Solve one maze (bytes, rows joined by '\\n', trailing '\\n')."""
    stride = maze.find(b"\n") + 1
    cols = stride - 1
    rows = len(maze) // stride
    cells = rows * cols
    s = maze.find(b"S")
    e = maze.find(b"E")
    if cells >= 2000:
        walls = maze.count(b"#")
        # Dense mazes (perfect/looped, dense no-path) have narrow
        # frontiers and possibly very long paths: cell engine.
        # Bytearray grid there, since visited/open ratio is low and
        # list conversion would not pay for itself.
        if walls * 25 >= cells * 11:  # density >= 0.44
            return solve_cell(maze, stride, s, e, walls * 2 < cells)
        # Estimate: bit engine costs ~Manhattan expansions of a
        # len(maze)-bit int; cell engine visits at most the two
        # Manhattan diamonds, capped by the open-cell count.
        manhattan = abs(s // stride - e // stride) + abs(s % stride - e % stride)
        visited_est = manhattan * manhattan // 2
        open_cells = cells - walls
        if visited_est > open_cells:
            visited_est = open_cells
        if manhattan * len(maze) < visited_est * 2058:
            ans = solve_bit(maze, stride, s, e)
            if ans is not None:
                return ans
    return solve_cell(maze, stride, s, e, True)


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(in_dir)):
        path = os.path.join(in_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        answers = []
        for piece in data.split(b"\n\n"):
            if piece.endswith(b"\n"):
                piece = piece[:-1]
            if not piece:
                continue
            answers.append(str(solve_maze(piece + b"\n")))
        out_name = name[:-3] + ".out" if name.endswith(".in") else name + ".out"
        with open(os.path.join(out_dir, out_name), "wb") as fh:
            fh.write(("\n".join(answers) + "\n").encode())


if __name__ == "__main__":
    main()
