"""Benchmark comparison page of the slack walls: one row per design, from data given at build time.

`heimdall walls-page --out FILE.html SPEC...`; a SPEC is `PATH` (scanned) or `GROUP:DESIGN=PATH`.
A PATH is one of
  - a flow directory of `odin3-flow --walls` (has `walls/walls.json`) or its `walls/` directory;
  - a `walls.json` file of such a run;
  - a JSON file with a list of per-design rows (a Mimir export aggregate, `row_of_aggregate`);
  - a directory of the above (one level down).
The page is a single HTML file with the rows inline. It holds study data until the paper: it
carries a LOCAL ONLY banner and `noindex`, and `write_page` refuses a directory that holds a built
public site (unless that directory is marked LOCAL-ONLY.txt). The public `heimdall site` build
never includes it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from heimdall.serve import WEB

LOCAL_MARK = "LOCAL-ONLY.txt"
TEMPLATE = "wallscompare.html"
VIEW_JS = "wallsview.js"


class TableError(Exception):
    pass


def _med(block: Any) -> float | None:
    if isinstance(block, dict):
        v = block.get("median")
        return float(v) if v is not None else None
    return float(block) if isinstance(block, int | float) else None


def row_of_record(rec: dict[str, Any], design: str, group: str, luts: int | None) -> dict[str, Any]:
    """A row from the walls.json record of one flow run: the medians over the seeds when the run has
    them, else the single run."""
    if not isinstance(rec.get("wall"), dict):
        raise TableError(f"{design or 'record'}: not a walls.json record (no wall block)")
    wall = rec["wall"]
    seeds = rec.get("seeds") or {}
    sw: dict[str, Any] = seeds["wall"] if isinstance(seeds.get("wall"), dict) else {}
    balls: dict[str, Any] = seeds["balls"] if isinstance(seeds.get("balls"), dict) else {}
    ties = rec.get("ties", {})
    prov = rec.get("provenance", {})
    if sw:
        row = {
            "runs": int(seeds.get("runs", 1)),
            "h1": _med(sw.get("h1")),
            "h2": _med(sw.get("h2")),
            "h5": _med(sw.get("h5")),
            "h10": _med(sw.get("h10")),
            "klass": sw.get("class"),
            "break5": _med(sw.get("break5")),
            "words5": _med(sw.get("words5")),
            "bits_per_word5": _med(sw.get("bits_per_word5")),
            "max_bits5": _med(sw.get("max_bits5")),
            "trunk5": _med(sw.get("trunk5")),
            "cpd_ns": _med(sw.get("cpd_ns")),
        }
    else:
        row = {
            "runs": 1,
            "h1": wall.get("h1"),
            "h2": wall.get("h2"),
            "h5": wall.get("h5"),
            "h10": wall.get("h10"),
            "klass": wall.get("class"),
            "break5": ties.get("break5"),
            "words5": prov.get("words5"),
            "bits_per_word5": prov.get("bits_per_word5"),
            "max_bits5": prov.get("max_bits5"),
            "trunk5": ties.get("trunk5"),
            "cpd_ns": wall.get("cpd_ns"),
        }
    row.update(
        {
            "design": design,
            "group": group,
            "size_class": "",
            "luts": luts,
            "endpoints": wall.get("endpoints"),
            "balls": balls.get("count"),
            "main_luts": balls.get("main_luts"),
            "source": "odin3-flow --walls",
        }
    )
    return row


TALL, MEDIUM = 10, 4  # class of h5: tall at 10 or more, medium at 4 to 9, short at 3 or fewer


def class_of(h5: float | None) -> str | None:
    """The documented class of a wall height (docs/user/slack-walls.md, Class)."""
    if h5 is None:
        return None
    return "tall" if h5 >= TALL else "medium" if h5 >= MEDIUM else "short"


def _first(*vals: Any) -> Any:
    return next((v for v in vals if v is not None), None)


def row_of_aggregate(a: dict[str, Any]) -> dict[str, Any]:
    """A row from a per-design record: an aggregate over runs (wall, provenance, balls) or one
    single run of the study files. The single-run field names are accepted as aliases, as in the
    Mimir importer: cut2, cut5 = break2, break5; d10 = d10_pct; W2, W5, Wc5 = words2, words5,
    cell_words5; bitsym5 = bit_symmetric5. A missing class is derived from h5."""
    w, p, b = a.get("wall", {}), a.get("provenance", {}), a.get("balls", {})
    m = re.search(r"\d+", str(a.get("run", "")))
    h5 = w.get("h5")
    words5 = _first(p.get("words5"), p.get("W5"))
    bits = p.get("bits_per_word5")
    if bits is None and h5 is not None and words5:
        bits = h5 / words5
    return {
        "design": a["design"],
        "group": a.get("group", ""),
        "size_class": a.get("size_class", ""),
        "luts": a.get("luts"),
        "endpoints": a.get("endpoints"),
        "cpd_ns": a.get("cpd_ns"),
        "runs": int(m.group()) if m and "placements" in str(a.get("run", "")) else 1,
        "h1": w.get("h1"),
        "h2": w.get("h2"),
        "h5": h5,
        "h10": w.get("h10"),
        "d10_pct": _first(w.get("d10_pct"), w.get("d10")),
        "klass": w.get("klass") or w.get("class") or class_of(h5),
        "break2": _first(b.get("break2"), b.get("cut2")),
        "break5": _first(b.get("break5"), b.get("cut5")),
        "words2": _first(p.get("words2"), p.get("W2")),
        "words5": words5,
        "cell_words5": _first(p.get("cell_words5"), p.get("Wc5")),
        "bits_per_word5": bits,
        "max_bits5": p.get("max_bits5"),
        "bit_symmetric5": _first(p.get("bit_symmetric5"), p.get("bitsym5")),
        "trunk5": b.get("trunk5"),
        "balls": b.get("count"),
        "main_luts": b.get("main_luts"),
        "source": a.get("source", "aggregate"),
    }


def _median(vals: list[float]) -> float:
    v = sorted(vals)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


NUMERIC = (
    "luts", "endpoints", "cpd_ns", "h1", "h2", "h5", "h10", "d10_pct", "break2", "break5",
    "words2", "words5", "cell_words5", "bits_per_word5", "max_bits5", "bit_symmetric5", "trunk5",
    "balls", "main_luts",
)  # fmt: skip


def merge_runs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per (group, design, source): several runs of a design from one source become one row
    with the median of each field; `runs` is the number of runs and the class is that of the median
    h5. A single row is kept as it is."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["group"], r["design"], r["source"]), []).append(r)
    out: list[dict[str, Any]] = []
    for g in groups.values():
        if len(g) == 1:
            out.append(g[0])
            continue
        row = dict(g[0])
        for k in NUMERIC:
            vals = [float(r[k]) for r in g if r.get(k) is not None]
            row[k] = _median(vals) if vals else None
        row["runs"] = sum(int(r.get("runs") or 1) for r in g)
        row["klass"] = class_of(row["h5"]) or g[0].get("klass")
        out.append(row)
    return out


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TableError(f"{path}: {e}") from e


def _flow_luts(walls_dir: Path) -> int | None:
    for up in (walls_dir.parent, walls_dir.parent.parent):  # pass1/walls: the flow is two up
        s = up / "summary.json"
        if s.is_file():
            d = _read(s)
            v = d.get("luts") if isinstance(d, dict) else None
            return int(v) if isinstance(v, int | float) else None
    return None


def _walls_dir(path: Path) -> Path | None:
    """`walls/` of a flow, else `pass1/walls/` (a two-pass run keeps its seeds there), else the
    directory itself when it holds walls.json."""
    for d in (path / "walls", path / "pass1" / "walls", path):
        if (d / "walls.json").is_file():
            return d
    return None


def rows_of(path: Path, design: str = "", group: str = "") -> list[dict[str, Any]]:
    """Every row found at `path` (see the module text)."""
    if path.is_file():
        data = _read(path)
        if isinstance(data, list):
            agg = [row_of_aggregate(a) for a in data]
            for r in agg:
                r["group"] = r["group"] or group
            return agg
        if isinstance(data, dict) and "wall" in data:
            d = path.parent
            name = design or (d.parent.name if d.name == "walls" else d.name)
            return [row_of_record(data, name, group, _flow_luts(d))]
        raise TableError(f"{path}: not a walls.json record or a list of rows")
    if not path.is_dir():
        raise TableError(f"{path}: no such file or directory")
    wd = _walls_dir(path)
    if wd is not None:
        flow = wd.parent.parent if wd.parent.name == "pass1" else wd.parent
        name = design or (flow.name if wd.name == "walls" else wd.name)
        if name in ("flow", "run") and wd.name == "walls":
            name = flow.parent.name
        row = row_of_record(_read(wd / "walls.json"), name, group, _flow_luts(wd))
        if wd.parent.name == "pass1":
            row["dir"] = "pass1/walls"  # a two-pass run: the seeds of pass 1
        return [row]
    rows: list[dict[str, Any]] = []
    for sub in sorted(p for p in path.iterdir() if p.is_dir()):
        sd = _walls_dir(sub)
        if sd is not None:
            rows.extend(rows_of(sub, "", group))
    for f in sorted(path.glob("*.json")):
        try:
            rows.extend(rows_of(f, f.stem, group))
        except TableError:
            continue  # a stray manifest.json or summary.json is not a walls record
    if not rows:
        raise TableError(f"{path}: no walls data found")
    return rows


def parse_spec(text: str, default_group: str = "") -> list[dict[str, Any]]:
    """`PATH` or `GROUP:DESIGN=PATH`."""
    head, sep, rest = text.partition("=")
    group, colon, design = head.partition(":")
    if sep and colon and group and design:
        return rows_of(Path(rest), design, group)
    return rows_of(Path(text), "", default_group)


def collect(specs: list[str], default_group: str = "") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for s in specs:
        rows.extend(parse_spec(s, default_group))
    rows = merge_runs(rows)
    rows.sort(key=lambda r: (r["group"], r["luts"] or 0, r["design"], r["source"]))
    return rows


def page_html(rows: list[dict[str, Any]], title: str = "Slack walls: benchmark comparison") -> str:
    """The self-contained page: the viewer helpers and the rows are inline."""
    tpl = (WEB / TEMPLATE).read_text(encoding="utf-8")
    js = (WEB / VIEW_JS).read_text(encoding="utf-8")
    js = re.sub(r"^export ", "", js, flags=re.M)
    data = json.dumps(rows, sort_keys=True).replace("</", "<\\/")
    return (
        tpl.replace("@@TITLE@@", title)
        .replace("/*@@WALLSVIEW@@*/", js)
        .replace("/*@@ROWS@@*/[]", data)
    )


def write_page(out: Path, rows: list[dict[str, Any]], title: str = "") -> None:
    """Write the page; refuse to put study data into a directory that holds a public site."""
    d = out.resolve().parent
    for up in (d, *d.parents):
        built = (up / "_assets").is_dir() or (up / "bundle" / "manifest.json").is_file()
        built = built or (up / "manifest.json").is_file()
        if built and not (up / LOCAL_MARK).is_file():
            raise TableError(
                f"{up} is, or is inside, a built site: the wall page is local only, "
                "write it elsewhere"
            )
    out.write_text(page_html(rows, title) if title else page_html(rows), encoding="utf-8")
