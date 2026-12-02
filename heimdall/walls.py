"""Slack walls and critical balls (Odin III `odin3-flow --walls`) carried into a bundle.

Input is the `walls/` directory of a flow run: `walls.json` (the record), `walls.tsv` (one row per
wall word of run 1), `words-seeds.tsv` (N >= 2 runs) and `luts.tsv` (N >= 10 runs: rho, ball,
cruciality per LUT). Heimdall does not measure the wall again: the numbers come from the files.
What it adds is the join to the plane objects, from the setup paths of the bundle (`paths.json`):

    wall_member   1 = the object is on a path to an endpoint within 5 % of CPD of the worst one
    wall_word     rank of the wall word most of those paths end in (1 = most endpoints)
    trunk         1 = the LUT that most 5 % wall paths run through (the top trunk LUT)
    trunk_rank    rank of the LUT among the 20 LUTs on most 5 % wall paths (trunk.tsv; 1 = trunk)
    ball_id       critical ball number of the N-run measurement (empty outside a ball)
    rho_n, rho_c  criticality index over the runs (near-critical, on the worst path)
    cruciality    correlation of the LUT's path delay with CPD over the runs

and the file `walls.json` of the bundle: the record, the endpoint slack histogram, the wall
words with the setup paths of each, the trunk. Definitions: docs/user/viz.md, help.html.

Exact words and trunk: a flow made by Odin III with `endpoints.tsv` and `trunk.tsv` in `walls/`
names the wall word of every endpoint within 10 % and the 20 LUTs on most wall paths of the run
itself, so `wall_word` and `trunk` are read from them. Older runs have neither file: the word is
then matched from the first source span of the endpoint atom and the trunk is the LUT on most
bundle paths; the panel says which was used.
This is study data until the paper: `heimdall site` leaves it out unless asked (site.py).
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from heimdall.export import Plane

VERSION = 1
XS = (1, 2, 5, 10)
WALL_X = 5  # the wall the per-object metrics and the word list use, in % of CPD
HIST_BINS = 30  # histogram of the relative endpoint slack: 1 % bins, the rest in `overflow`
PATH_CAP = 2000  # setup paths listed per word (the count is kept when the list is cut)
BIT = re.compile(r"^(.*)\[(\d+)\]$")
METRIC_NAMES = (
    "wall_member",
    "wall_word",
    "trunk",
    "trunk_rank",
    "ball_id",
    "rho_n",
    "rho_c",
    "cruciality",
)
HDL_METRICS = ("wall_member", "ball_id", "rho_n", "rho_c", "cruciality")


class WallsError(Exception):
    pass


@dataclass(frozen=True)
class WallsData:
    record: dict[str, Any]
    words: list[dict[str, str]]  # walls.tsv rows
    seed_words: dict[str, dict[str, str]]  # words-seeds.tsv rows by word
    luts: dict[str, dict[str, str]]  # luts.tsv rows by atom name
    where: str = "walls"  # which directory of the flow was read: `walls` or `pass1/walls`
    # endpoints.tsv rows by (atom, pad): a register and an output pad can share the atom name
    endpoints: dict[tuple[str, bool], dict[str, str]] = field(default_factory=dict)
    trunk_rows: list[dict[str, str]] = field(default_factory=list)  # trunk.tsv rows
    endpoints_file: bool = False  # endpoints.tsv is present (it may hold no row)
    trunk_present: bool = False  # trunk.tsv is present (it may hold only the header)


def find(flow: Path) -> Path | None:
    """`walls/` of the flow, else `pass1/walls/` (two-pass: the seeds of pass 1)."""
    for d in (flow / "walls", flow / "pass1" / "walls"):
        if (d / "walls.json").is_file():
            return d
    return None


def _tsv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def load(flow: Path, public: bool = False) -> WallsData | None:
    """The wall files of a flow run, or None when it has none. `public` is for a page of the
    public site: only `walls/` of the run itself is read (never `pass1/walls`), and only its first
    run (no seeds block, no words-seeds.tsv, no luts.tsv), so the panel is one run."""
    d = find(flow)
    if d is None or (public and d.parent.name == "pass1"):
        return None
    try:
        rec = json.loads((d / "walls.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise WallsError(f"{d / 'walls.json'}: {e}") from e
    if not isinstance(rec, dict) or not isinstance(rec.get("wall"), dict):
        raise WallsError(f"{d / 'walls.json'}: no wall record")
    if public:
        rec = _single_run(rec)
    return WallsData(
        rec,
        _tsv(d / "walls.tsv"),
        {} if public else {r["word"]: r for r in _tsv(d / "words-seeds.tsv")},
        {} if public else {r["lut"]: r for r in _tsv(d / "luts.tsv")},
        "pass1/walls" if d.parent.name == "pass1" else "walls",
        {
            (r["endpoint"], r.get("pad") == "1"): r
            for r in _tsv(d / "endpoints.tsv")
            if r.get("endpoint")
        },
        _tsv(d / "trunk.tsv"),
        (d / "endpoints.tsv").is_file(),
        (d / "trunk.tsv").is_file(),
    )


PUBLIC_KEYS = (
    "wall",
    "provenance",
    "ties",
    "headroom",
    "report",
    "name_map",
)  # the run-1 keys of walls.json a public page may carry; nothing else is copied


def _single_run(rec: dict[str, Any]) -> dict[str, Any]:
    """The record of run 1 alone, built from an allow-list of keys: no seeds block, no seed
    bookkeeping and no per-seed channel widths (they would show that a multi-seed study exists)."""
    out: dict[str, Any] = {k: rec[k] for k in PUBLIC_KEYS if k in rec}
    cw = rec.get("channel_width")
    if isinstance(cw, dict) and "mode" in cw:
        out["channel_width"] = {"mode": cw["mode"]}
    out.update(label="single run", seeds_requested=1, seeds_routed=1)
    return out


def _num(s: str | None) -> float | None:
    try:
        return float(s) if s not in (None, "") else None
    except ValueError:
        return None


def _int(s: str | None) -> int:
    v = _num(s)
    return int(v) if v is not None else 0


def endpoint_atom(end: str) -> tuple[str, bool]:
    """Atom name of a setup-report endpoint and whether it is an output pad."""
    if end.startswith("out:"):
        atom = end[4:]
        return (atom.rpartition(".")[0] if ".outpad" in atom else atom), True
    return end.rpartition(".")[0] or end, False


def word_key(end: str, where: dict[str, str]) -> str | None:
    """The wall word of an endpoint, in the key form of walls.tsv; `where` maps an atom to
    `file:line`. None when the word cannot be told (the atom has no source span)."""
    atom, pad = endpoint_atom(end)
    m = BIT.match(atom)
    if m:
        return ("out:" if pad else "reg:") + m.group(1)
    loc = where.get(atom)
    return ("padstmt:" if pad else "stmt:") + loc if loc else None


def _where(lut: Plane) -> dict[str, str]:
    """Atom name to `file:line` of its first source span (the statement the word is named by)."""
    out: dict[str, str] = {}
    for oid, src in zip(lut.ids, lut.src, strict=True):
        if src:
            out[oid.split("/", 1)[-1]] = f"{src[0][0]}:{src[0][1].split('.', 1)[0]}"
    return out


def _is_lut(lut: Plane, i: int) -> bool:
    fanin = lut.metrics.get("fanin", [None] * len(lut.ids))[i]
    return lut.type[i] == "names" and (fanin is None or fanin >= 2)


def _ranked_words(data: WallsData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for r in data.words:
        e5 = _int(r.get("endpoints_5pct"))
        s = data.seed_words.get(r["word"])
        rows.append(
            {
                "word": r["word"],
                "label": r.get("label", r["word"]),
                "e2": _int(r.get("endpoints_2pct")),
                "e5": e5,
                "e10": _int(r.get("endpoints_10pct")),
                "luts5": _int(r.get("luts_5pct")),
                "runs5": _int(s["runs_in_wall5"]) if s else None,
                "share_runs": _num(s["share_of_runs"]) if s else None,
                "median": _num(s["endpoints_median"]) if s else None,
            }
        )
    rows.sort(key=lambda w: (-w["e5"], -w["e10"], w["label"]))
    rank = 0
    for w in rows:
        if w["e5"] > 0:
            rank += 1
            w["rank"] = rank
        else:
            w["rank"] = None
        key = w["word"]
        stmt = key.split("stmt:", 1)[1] if "stmt:" in key else ""
        file, _, line = stmt.rpartition(":")
        w["file"] = file or None
        w["line"] = int(line) if line.isdigit() else None
    return rows


def _word_of_path(
    end: str,
    where: dict[str, str],
    exact: dict[tuple[str, bool], str] | None,
    used: dict[str, set[tuple[str, bool]]],
) -> str | None:
    """The word of a path's endpoint: the exact one of endpoints.tsv when the run has it for this
    endpoint, else the first-source-span match. `used` collects the endpoints of each kind."""
    if exact is not None:
        ep = endpoint_atom(end)
        if ep in exact:
            used["exact"].add(ep)
            return exact[ep]
    key = word_key(end, where)
    used["matched"].add(endpoint_atom(end))
    return key


def analyse_paths(
    paths: list[dict[str, Any]],
    cpd: float,
    lut: Plane,
    words: list[dict[str, Any]],
    exact: dict[tuple[str, bool], str] | None = None,
) -> dict[str, Any]:
    """Relative slack, histogram, wall paths per word and the trunk, from the setup paths.
    `exact` maps an (endpoint atom, is output pad) to its word (endpoints.tsv); without it,
    or for an endpoint it does not hold, the word is matched from the source span of the atom."""
    if not paths or cpd <= 0:
        return {}
    least = min(p["slack"] for p in paths)
    rel = [(p["slack"] - least) / cpd * 100.0 for p in paths]
    worst_of: dict[str, float] = {}
    for p, r in zip(paths, rel, strict=True):
        key = p["end"] or f"#{p['n']}"
        worst_of[key] = min(r, worst_of.get(key, r))
    counts = [0] * HIST_BINS
    over = 0
    for r in worst_of.values():
        if r >= HIST_BINS:
            over += 1
        else:
            counts[int(r)] += 1
    ends = sorted(worst_of.values())
    height = {x: sum(1 for r in ends if r <= x + 1e-9) for x in XS}
    where = _where(lut)
    rank_of = {w["word"]: w["rank"] for w in words if w["rank"]}
    idx = {oid: i for i, oid in enumerate(lut.ids)}
    per_word: dict[str, list[int]] = {}
    member: dict[str, int] = {}
    vote: dict[str, dict[int, int]] = {}
    through: dict[str, int] = {}
    n_lut_paths = 0
    used: dict[str, set[tuple[str, bool]]] = {"exact": set(), "matched": set()}
    for k, (p, r) in enumerate(zip(paths, rel, strict=True)):
        if r > WALL_X + 1e-9:
            continue
        key = _word_of_path(p["end"], where, exact, used)
        rk = rank_of.get(key) if key else None
        if rk:
            per_word.setdefault(key or "", []).append(k)
        luts = [i for i in p["lut"] if i in idx and _is_lut(lut, idx[i])]
        n_lut_paths += 1 if luts else 0
        for i in p["lut"]:
            if i not in idx:
                continue
            member[i] = 1
            if rk:
                v = vote.setdefault(i, {})
                v[rk] = v.get(rk, 0) + 1
        for i in set(luts):
            through[i] = through.get(i, 0) + 1
    trunk = None
    if through:
        tid = min(through, key=lambda i: (-through[i], i))
        trunk = {
            "id": tid,
            "paths": through[tid],
            "of": n_lut_paths,
            "share": through[tid] / n_lut_paths,
        }
    return {
        "least_slack": least,
        "heights": height,
        "hist": {"bin_pct": 1, "counts": counts, "overflow": over, "endpoints": len(worst_of)},
        "per_word": per_word,
        "member": member,
        "word_of": {i: min(v, key=lambda r: (-v[r], r)) for i, v in vote.items()},
        "trunk": trunk,
        "wall_paths": sum(1 for r in rel if r <= WALL_X + 1e-9),
        "n_lut_paths": n_lut_paths,
        "word_endpoints": {k: len(v) for k, v in used.items()},
    }


def _hdl_agg(
    links: list[tuple[str, str, str, str]], hdl: Plane, lut_vals: dict[str, float], how: str
) -> dict[str, float]:
    hdl_ids = set(hdl.ids)
    out: dict[str, float] = {}
    for a, b, _kind, _conf in links:
        if a in hdl_ids and b in lut_vals:
            v = lut_vals[b]
            if a not in out:
                out[a] = v
            else:
                out[a] = max(out[a], v) if how == "max" else min(out[a], v)
    return out


def apply(
    planes: dict[str, Plane],
    links: list[tuple[str, str, str, str]],
    paths: list[dict[str, Any]],
    data: WallsData,
) -> dict[str, Any]:
    """Add the wall metrics to the lut, placed and hdl planes; return the bundle's walls.json."""
    lut = planes["lut"]
    rec = data.record
    words = _ranked_words(data)
    cpd = float(rec["wall"].get("cpd_ns") or 0.0)
    exact = {k: r["word"] for k, r in data.endpoints.items() if r.get("word")} or None
    an = analyse_paths(paths, cpd, lut, words, exact)
    notes: list[str] = []
    if data.where != "walls":
        notes.append(
            f"read from {data.where}: no walls/ in the flow (two-pass run); these are the seeds "
            "of pass 1, so objects of pass 2 may not match"
        )
    notes.extend(_record_notes(rec))
    cols: dict[str, dict[str, float]] = {n: {} for n in METRIC_NAMES}
    local = {oid: oid.split("/", 1)[-1] for oid in lut.ids}
    if an:
        for oid in lut.ids:
            cols["wall_member"][oid] = float(an["member"].get(oid, 0))
            cols["trunk"][oid] = 1.0 if an["trunk"] and an["trunk"]["id"] == oid else 0.0
        for oid, rk in an["word_of"].items():
            cols["wall_word"][oid] = float(rk)
        for r in XS:
            rec_h = rec["wall"].get(f"h{r}")
            if rec_h is not None and an["heights"][r] != rec_h:
                notes.append(
                    f"h{r}: {an['heights'][r]} endpoints in the bundle's setup paths, "
                    f"{rec_h} in walls.json (the report was cut or the paths differ)"
                )
    else:
        notes.append("no setup paths in the bundle: wall_member, wall_word and trunk are empty")
    missing = 0
    by_atom = {v: k for k, v in local.items()}
    trunk_info = _exact_trunk(data.trunk_rows, by_atom, cols, an, notes)
    for atom, row in data.luts.items():
        found = by_atom.get(atom)
        if found is None:
            missing += 1
            continue
        for name, col in (
            ("ball_id", "ball"),
            ("rho_n", "rho_N"),
            ("rho_c", "rho_C"),
            ("cruciality", "cruciality"),
        ):
            v = _num(row.get(col))
            if v is not None:
                cols[name][found] = v
    if missing:
        notes.append(f"luts.tsv: {missing} of {len(data.luts)} LUTs are not in the bundle")
    for name, vals in cols.items():
        if vals:
            lut.set_metric(name, vals)
    placed = planes.get("placed")
    if placed is not None:
        for name, vals in cols.items():
            if vals:
                by_name = {local[o]: v for o, v in vals.items()}
                placed.set_metric(
                    name,
                    {
                        i: by_name[n]
                        for i, n in zip(placed.ids, placed.name, strict=True)
                        if n in by_name
                    },
                )
    hdl = planes.get("hdl")
    if hdl is not None:
        for name in HDL_METRICS:
            if cols[name]:
                hdl.set_metric(
                    name, _hdl_agg(links, hdl, cols[name], "min" if name == "ball_id" else "max")
                )
    for w in words:
        pidx = an.get("per_word", {}).get(w["word"], []) if an else []
        w["paths"] = pidx[:PATH_CAP]
        w["paths_total"] = len(pidx)
    return {
        "version": VERSION,
        "label": rec.get("label", "single run"),
        "wall": rec["wall"],
        "provenance": rec.get("provenance", {}),
        "ties": rec.get("ties", {}),
        "headroom": rec.get("headroom", {}),
        "report": rec.get("report", {}),
        "channel_width": rec.get("channel_width", {}),
        "name_map": rec.get("name_map"),
        "seeds_requested": rec.get("seeds_requested", 1),
        "seeds_routed": rec.get("seeds_routed", 1),
        "failed_seeds": _list(rec.get("failed_seeds")),
        "seeds": _seeds(rec.get("seeds")),
        "hist": an.get("hist"),
        "wall_x": WALL_X,
        "bands": list(XS),
        "words": words,
        "trunk": trunk_info["trunk"] if trunk_info else an.get("trunk"),
        "trunk_source": "trunk.tsv" if trunk_info else "bundle setup paths",
        "trunk_luts": trunk_info["luts"] if trunk_info else {},
        "trunk_file": data.trunk_present,
        "word_source": _word_source(an, exact is not None, data.endpoints_file),
        "balls_in_bundle": sorted({int(v) for v in cols["ball_id"].values()}),
        "has_luts": bool(data.luts),
        "dir": data.where,
        "notes": notes,
    }


def _word_source(an: dict[str, Any], has_rows: bool, file_present: bool = False) -> dict[str, Any]:
    """Which rule named the wall words, and for how many wall endpoints each rule was used.
    `file` tells whether endpoints.tsv exists at all (it may hold no endpoint of the bundle)."""
    n = an.get("word_endpoints", {}) if an else {}
    exact, matched = n.get("exact", 0), n.get("matched", 0)
    if has_rows and not matched:
        src = "endpoints.tsv"
    elif has_rows and exact:
        src = "endpoints.tsv, first source span for the rest"
    else:
        src = "first source span"
    return {"source": src, "exact": exact, "matched": matched, "file": file_present or has_rows}


def _trunk_row(r: dict[str, str], by_atom: dict[str, str]) -> dict[str, Any]:
    share = _num(r.get("share")) or 0.0
    paths = _int(r.get("paths_through"))
    return {
        "id": by_atom.get(r.get("atom", "")),
        "atom": r.get("atom", ""),
        "rank": _int(r.get("rank")),
        "name": r.get("prov_name") or None,
        "file_line": r.get("file_line") or None,
        "paths": paths,
        "of": round(paths / share) if share > 0 else 0,  # about: share is rounded in the file
        "share": share,
        "fanout": _int(r.get("fanout")),
        "in_min_cut": r.get("in_min_cut") == "1",
    }


def _exact_trunk(
    rows: list[dict[str, str]],
    by_atom: dict[str, str],
    cols: dict[str, dict[str, float]],
    an: dict[str, Any],
    notes: list[str],
) -> dict[str, Any] | None:
    """The trunk of trunk.tsv (the LUTs on most wall paths of the run, x = 2 and 5): marks the
    trunk and trunk_rank metrics and returns the trunk record and the lists. None when the run
    has no trunk.tsv or it holds no LUT at 5 % that is in the bundle."""
    lists: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r.get("x") in ("2", "5"):
            lists.setdefault(r["x"], []).append(_trunk_row(r, by_atom))
    for v in lists.values():
        v.sort(key=lambda t: t["rank"])
    top = lists.get("5", [])
    if not top or top[0]["id"] is None:
        if top:
            notes.append(
                f"trunk.tsv: the trunk LUT {top[0]['atom']} is not in the bundle; the trunk is "
                "taken from the bundle's setup paths"
            )
        return None
    for oid in by_atom.values():
        cols["trunk"][oid] = 0.0
    cols["trunk"][top[0]["id"]] = 1.0
    for t in top:
        if t["id"] is not None:
            cols["trunk_rank"][t["id"]] = float(t["rank"])
    skipped = sum(1 for t in top if t["id"] is None)
    if skipped:
        notes.append(f"trunk.tsv: {skipped} of {len(top)} trunk LUTs are not in the bundle")
    if an and an.get("trunk") and an["trunk"]["id"] != top[0]["id"]:
        notes.append(
            "the trunk of trunk.tsv (the exact count over the run's paths) differs from the LUT on "
            "most paths of the bundle's setup report; the file is used"
        )
    return {"trunk": top[0], "luts": {k: lists[k] for k in sorted(lists)}}


def _list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else []


def _record_notes(rec: dict[str, Any]) -> list[str]:
    """Caveats the numbers of the panel need, read from the walls.json record of Odin III."""
    notes: list[str] = []
    rep = rec.get("report")
    rep = rep if isinstance(rep, dict) else {}
    if rep.get("truncated"):
        sat = rep.get("saturated_at") or []
        which = (
            f" (margins {', '.join(f'{x} %' for x in sat)})"
            if isinstance(sat, list) and sat
            else ""
        )
        notes.append(
            "the setup report was cut: wall heights and word counts are lower bounds" + which
        )
    if rep.get("multi_clock"):
        notes.append(
            str(rep.get("multi_clock_note") or "the wall is over all clock domains together")
            + f" ({rep.get('clocks', 'several')} clocks)"
        )
    failed = rec.get("failed_seeds")
    if isinstance(failed, list) and failed:
        req = rec.get("seeds_requested", len(failed))
        notes.append(
            f"{len(failed)} of {req} requested seeds did not route and are left out of the "
            "statistics over the seeds"
        )
    if rec.get("name_map") is False:
        notes.append(
            "the run had no name map: every endpoint is its own word, so the wall words and "
            "the word counts of the headroom are not meaningful"
        )
    return notes


def _seeds(s: dict[str, Any] | None) -> dict[str, Any] | None:
    """The seeds block of walls.json without the per-word frequency list (it is in the words)."""
    if not s:
        return None
    out = dict(s)
    if isinstance(out.get("wall"), dict):
        out["wall"] = {k: v for k, v in out["wall"].items() if k != "word_freq5"}
    return out


def summary(w: dict[str, Any], public_sha256: str | None = None) -> dict[str, Any]:
    """The few numbers the manifest carries (the viewer reads the rest from walls.json). With
    `public_sha256` (the hash of the bundle's walls.json) the record is that of a public page's own
    run: `local_only` is false and `own_run` is true; `heimdall site` checks both and the hash
    before it lets the data into a public site."""
    wall = w["wall"]
    out: dict[str, Any] = {
        "file": "walls.json",
        "class": wall.get("class"),
        "h5": wall.get("h5"),
        "label": w["label"],
        "dir": w.get("dir", "walls"),
        "local_only": public_sha256 is None,
    }
    if public_sha256 is not None:
        out.update(own_run=True, sha256=public_sha256)
    return out


def dump(w: dict[str, Any]) -> str:
    return json.dumps(w, sort_keys=True, separators=(",", ":"))
