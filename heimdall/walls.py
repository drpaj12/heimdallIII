"""Slack walls and critical balls (Odin III `odin3-flow --walls`) carried into a bundle.

Input is the `walls/` directory of a flow run: `walls.json` (the record), `walls.tsv` (one row per
wall word of run 1), `words-seeds.tsv` (N >= 2 runs) and `luts.tsv` (N >= 10 runs: rho, ball,
cruciality per LUT). Heimdall does not measure the wall again: the numbers come from the files.
What it adds is the join to the plane objects, from the setup paths of the bundle (`paths.json`):

    wall_member   1 = the object is on a path to an endpoint within 5 % of CPD of the worst one
    wall_word     rank of the wall word most of those paths end in (1 = most endpoints)
    trunk         1 = the LUT that most 5 % wall paths run through (the top trunk LUT)
    ball_id       critical ball number of the N-run measurement (empty outside a ball)
    rho_n, rho_c  criticality index over the runs (near-critical, on the worst path)
    cruciality    correlation of the LUT's path delay with CPD over the runs

and the file `walls.json` of the bundle: the record, the endpoint slack histogram, the wall
words with the setup paths of each, the trunk. Definitions: docs/user/viz.md, help.html.
This is study data until the paper: `heimdall site` leaves it out unless asked (site.py).
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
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
METRIC_NAMES = ("wall_member", "wall_word", "trunk", "ball_id", "rho_n", "rho_c", "cruciality")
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


def load(flow: Path) -> WallsData | None:
    """The wall files of a flow run, or None when it has none."""
    d = find(flow)
    if d is None:
        return None
    try:
        rec = json.loads((d / "walls.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise WallsError(f"{d / 'walls.json'}: {e}") from e
    if not isinstance(rec, dict) or not isinstance(rec.get("wall"), dict):
        raise WallsError(f"{d / 'walls.json'}: no wall record")
    return WallsData(
        rec,
        _tsv(d / "walls.tsv"),
        {r["word"]: r for r in _tsv(d / "words-seeds.tsv")},
        {r["lut"]: r for r in _tsv(d / "luts.tsv")},
        "pass1/walls" if d.parent.name == "pass1" else "walls",
    )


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


def analyse_paths(
    paths: list[dict[str, Any]], cpd: float, lut: Plane, words: list[dict[str, Any]]
) -> dict[str, Any]:
    """Relative slack, histogram, wall paths per word and the trunk, from the setup paths."""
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
    for k, (p, r) in enumerate(zip(paths, rel, strict=True)):
        if r > WALL_X + 1e-9:
            continue
        key = word_key(p["end"], where)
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
    an = analyse_paths(paths, cpd, lut, words)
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
        "trunk": an.get("trunk"),
        "balls_in_bundle": sorted({int(v) for v in cols["ball_id"].values()}),
        "has_luts": bool(data.luts),
        "dir": data.where,
        "notes": notes,
    }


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


def summary(w: dict[str, Any]) -> dict[str, Any]:
    """The few numbers the manifest carries (the viewer reads the rest from walls.json)."""
    wall = w["wall"]
    return {
        "file": "walls.json",
        "class": wall.get("class"),
        "h5": wall.get("h5"),
        "label": w["label"],
        "dir": w.get("dir", "walls"),
        "local_only": True,
    }


def dump(w: dict[str, Any]) -> str:
    return json.dumps(w, sort_keys=True, separators=(",", ":"))
