"""Static site builder: `heimdall site --out DIR --base-url URL SPEC...` (spec 2026-11-05, 3).

Layout of DIR:
  index.html              table of the benchmarks
  help.html, guide.html   the one help page and the "How to use" guide (images in _assets/images)
  _assets/<id>/           shared viewer assets (app.js, vendor/, images/, order.json);
                          <id> is `<version>-<hash>`: a changed asset gets a new URL, so a
                          cache cannot serve an old file with a new page
  <suite>-<design>/       index.html (viewer), bundle/ (manifest.json plus gzip parts)

Every bundle JSON file is gzipped (mtime 0, so rebuilds are byte-identical) and cut into parts
of at most PART_BYTES; the manifest `parts` map lists the parts of each file in order. The
viewer joins and gunzips them.
Links are relative, so the site works from any static host. Standard library only.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import re
import shutil
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heimdall import __version__, analytics, flows, order
from heimdall.serve import WEB

PART_BYTES = 40_000_000  # hard limit per file is 50 MB
DEFAULT_CATALOGUE = "https://drpaj12.github.io/mimirIII/benchmarks/catalogue.html"
BASE_URL_DEFAULT = "https://drpeterjamieson.com/RESEARCH/HEIMDALL/"


class SiteError(Exception):
    pass


@dataclass(frozen=True)
class Spec:
    suite: str
    design: str
    flow: Path
    src: tuple[Path, ...] = ()
    what: str = ""
    catalogue: str = ""
    lef: Path | None = None
    note: str = ""  # shown on the page under the title (manifest "note")

    @property
    def slug(self) -> str:
        return f"{self.suite}-{self.design}"


def parse_spec(text: str) -> Spec:
    """`SUITE:DESIGN=FLOW_DIR[,src=DIR][,what=TEXT][,note=TEXT][,catalogue=URL]` (no comma)."""
    head, sep, rest = text.partition("=")
    suite, colon, design = head.partition(":")
    if not (sep and colon and suite and design):
        raise SiteError(f"bad spec {text!r}: want SUITE:DESIGN=FLOW_DIR[,key=value...]")
    fields = rest.split(",")
    src: list[Path] = []
    what = catalogue = note = ""
    lef: Path | None = None
    for f in fields[1:]:
        k, _, v = f.partition("=")
        if k == "src":
            src.append(Path(v))
        elif k == "what":
            what = v
        elif k == "note":
            note = v
        elif k == "catalogue":
            catalogue = v
        elif k == "lef":
            lef = Path(v)
        elif what and "=" not in f:
            what += "," + f  # a comma inside the description
        else:
            raise SiteError(f"bad spec {text!r}: unknown key {k!r}")
    return Spec(suite, design, Path(fields[0]), tuple(src), what, catalogue, lef, note)


def parse_specs(args: list[str]) -> list[Spec]:
    """Each argument is a spec, or `@FILE` with one spec per line (blank and `#` lines skipped)."""
    out: list[Spec] = []
    for a in args:
        if a.startswith("@"):
            for line in Path(a[1:]).read_text(encoding="utf-8").splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    out.append(parse_spec(line.strip()))
        else:
            out.append(parse_spec(a))
    slugs = [s.slug for s in out]
    if len(set(slugs)) != len(slugs):
        raise SiteError("duplicate benchmark in specs")
    return out


def pack_bundle(bundle: Path, dest: Path, part_bytes: int = PART_BYTES) -> dict[str, list[str]]:
    """Copy `bundle` to `dest`: JSON files become gzip parts, other files (hdl/) are copied.
    Returns the manifest `parts` map; manifest.json itself stays plain and gets the map."""
    parts: dict[str, list[str]] = {}
    for f in sorted(p for p in bundle.rglob("*") if p.is_file()):
        rel = f.relative_to(bundle).as_posix()
        if rel == "manifest.json":
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if f.suffix != ".json":
            shutil.copyfile(f, out)
            continue
        blob = gzip.compress(f.read_bytes(), compresslevel=9, mtime=0)
        names = []
        for i in range(0, max(len(blob), 1), part_bytes):
            name = f"{rel}.gz.{i // part_bytes:03d}"
            (dest / name).write_bytes(blob[i : i + part_bytes])
            names.append(name)
        parts[rel] = names
    man = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    man["parts"] = parts
    (dest / "manifest.json").write_text(
        json.dumps(man, sort_keys=True, indent=1) + "\n", encoding="utf-8"
    )
    return parts


def lut_ff_counts(bundle: Path) -> tuple[int, int]:
    """(LUTs, flip-flops) from the lut plane of an exported bundle: type `latch` is a flip-flop."""
    path = bundle / "planes" / "lut.json"
    if not path.is_file():
        return 0, 0
    types = json.loads(path.read_text(encoding="utf-8")).get("type", [])
    ffs = sum(1 for t in types if t == "latch")
    return len(types) - ffs, ffs


def asset_id() -> str:
    """Name of the versioned asset directory: `v0.9.4-<8 hex of the content hash>`. The hash covers
    the path and bytes of every shared asset (the html templates are not assets), so equal content
    gives the same id and any change gives a new one."""
    h = hashlib.sha256()
    for f in sorted(p for p in WEB.rglob("*") if p.is_file() and p.name not in _TEMPLATES):
        h.update(f.relative_to(WEB).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return f"{version_label()}-{h.hexdigest()[:8]}"


_TEMPLATES = ("index.html", "help.html", "guide.html", "wallscompare.html")


def _viewer_page(text: str, aid: str, order_v: str = "") -> str:
    base = f"../_assets/{aid}/"
    order = f"{base}order.json" + (f"?v={order_v}" if order_v else "")
    return (
        text.replace("./vendor/", f"{base}vendor/")
        .replace("./app.js", f"{base}app.js")
        .replace('href="help.html"', 'href="../help.html"')
        .replace("<body>", f'<body data-order="{order}">')
        .replace("@@BUILD@@", aid)
    )


def version_label() -> str:
    """The label of `heimdall.__version__` (the one place): v0.7 for 0.7.0, v0.7.1 for 0.7.1."""
    v = __version__[:-2] if __version__.endswith(".0") else __version__
    return f"v{v}"


def _root_page(text: str, aid: str) -> str:
    """help.html and guide.html live at the site root; their pictures are in _assets/<id>/images."""
    text = text.replace('src="images/', f'src="_assets/{aid}/images/')
    return text.replace("@@VERSION@@", version_label())


_TRY = re.compile(r'<a class="tryit" href="@([^/"]+)/([^"]*)">(.*?)</a>', re.S)


def guide_page(text: str, slugs: set[str], aid: str) -> str:
    """Try-it links are written `@SLUG/?query` in the template; a benchmark that is not in this
    build loses its link (so every link in the built site resolves)."""

    def fix(m: re.Match[str]) -> str:
        slug, rest, label = m.groups()
        if slug in slugs:
            return f'<a class="tryit" href="{slug}/{rest}">{label}</a>'
        note = f"benchmark {html.escape(slug)} is not in this build"
        return f'<span class="tryit dim">{label} ({note})</span>'

    return _TRY.sub(fix, _root_page(text, aid))


def copy_assets(out: Path) -> str:
    """Replace `out/_assets` by `out/_assets/<id>/` (the shared assets); returns the id."""
    assets = out / "_assets"
    if assets.exists():
        shutil.rmtree(assets)
    aid = asset_id()
    shutil.copytree(WEB, assets / aid, ignore=shutil.ignore_patterns(*_TEMPLATES))
    return aid


def order_version(site: Path, aid: str) -> str:
    """Short hash of order.json (it changes with the rows, not with the assets)."""
    f = site / "_assets" / aid / "order.json"
    return hashlib.sha256(f.read_bytes()).hexdigest()[:8] if f.is_file() else ""


def write_viewer_pages(site: Path, aid: str) -> int:
    """(Re)write the viewer page of every benchmark directory of `site`; returns how many."""
    order_v = order_version(site, aid)
    viewer = _viewer_page((WEB / "index.html").read_text(encoding="utf-8"), aid, order_v)
    pages = sorted(p for p in site.iterdir() if (p / "bundle" / "manifest.json").is_file())
    for p in pages:
        (p / "index.html").write_text(viewer, encoding="utf-8")
    return len(pages)


LOCAL_MARK = "LOCAL-ONLY.txt"
# Written into the head of every comparison page (`heimdall walls-page`) by wallstable.py; a
# public build refuses any .html that carries it, whatever the file is called.
COMPARE_MARK = "heimdall-walls-compare"
# Metrics that only a multi-seed measurement fills (never on a single-run public page).
BALL_METRICS = ("ball_id", "rho_n", "rho_c", "cruciality")

# Study-data keys: as quoted JSON keys or values they must not appear in a public build.
WALL_KEYS = (
    "wall_member",
    "wall_word",
    "trunk",
    "trunk_rank",
    "ball_id",
    "rho_n",
    "rho_c",
    "cruciality",
    "walls",
    "wall_x",
    "seeds_routed",
    "removal_gain_pct",
    "balls_in_bundle",
)
_WALL_RE = re.compile(rb'"(?:' + b"|".join(k.encode() for k in WALL_KEYS) + rb')"')
_PART_RE = re.compile(r"^(?P<base>.+\.gz)\.(?P<n>\d{3})$")


def _decoded(files: list[Path]) -> bytes:
    """The content of a file, or of the gzip parts of one (joined in order), as it will be read."""
    raw = b"".join(f.read_bytes() for f in files)
    try:
        return gzip.decompress(raw)
    except (OSError, EOFError, zlib.error):
        return raw


def _shipped(site: Path, f: Path) -> bool:
    """A file under _assets/<id>/ that is byte for byte a shared viewer file: it names the metrics
    as code, not as data."""
    parts = f.relative_to(site).parts
    if len(parts) < 3 or parts[0] != "_assets":
        return False
    src = WEB.joinpath(*parts[2:])
    return src.is_file() and src.read_bytes() == f.read_bytes()


def _filled(vals: Any) -> bool:
    return isinstance(vals, list) and any(v is not None and v != "" for v in vals)


def _planes_clean(bundle: Path) -> bool:
    """True when no plane of the bundle holds data in a ball metric (ball_id, rho_*, cruciality):
    the public export leaves them out, so any value there is multi-seed data."""
    groups: dict[Path, list[Path]] = {}
    for f in sorted((bundle / "planes").glob("*")) if (bundle / "planes").is_dir() else []:
        m = _PART_RE.match(f.name)
        groups.setdefault(f.with_name(m["base"]) if m else f, []).append(f)
    for files in groups.values():
        try:
            doc = json.loads(_decoded(files))
        except (OSError, ValueError):
            return False
        metrics = doc.get("metrics") if isinstance(doc, dict) else None
        if isinstance(metrics, dict) and any(_filled(metrics.get(k)) for k in BALL_METRICS):
            return False
    return True


def _single_run_record(rec: Any) -> bool:
    """The shape of a public walls.json: one run, no seeds, no balls (checks shape, not origin)."""
    return (
        isinstance(rec, dict)
        and rec.get("label") == "single run"
        and rec.get("seeds_routed") == 1
        and not rec.get("seeds")
        and not rec.get("has_luts")
        and not rec.get("balls_in_bundle")
        and not rec.get("failed_seeds")
        and not (isinstance(rec.get("channel_width"), dict) and "per_seed" in rec["channel_width"])
    )


def _own_panel(page: Path) -> bool:
    """True when the page's bundle carries the slack-wall panel of its own flow run, as made by
    `--walls-panels`: the manifest says `own_run`, not `local_only`, the `walls/` directory, the
    hash of the bundle's walls.json matches the file, the record has the single-run shape (no
    seeds, no balls) and no plane holds ball metrics. This checks shape and consistency, not
    origin: a walls.json of another run that has the same shape would pass, so `--walls-panels`
    must be pointed only at the flow of the page itself."""
    bundle = page / "bundle"
    try:
        man = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    w = man.get("walls")
    if not isinstance(w, dict):
        return False
    if not (w.get("own_run") is True and w.get("local_only") is False and w.get("dir") == "walls"):
        return False
    names = (man.get("parts") or {}).get("walls.json")
    if not names or not isinstance(w.get("sha256"), str):
        return False
    if not all(
        isinstance(n, str) and n and Path(n).name == n and n not in (".", "..") for n in names
    ):
        return False
    if any(m.get("name") in BALL_METRICS for m in man.get("metrics", []) if isinstance(m, dict)):
        return False
    try:
        data = _decoded([bundle / n for n in names])
    except OSError:
        return False
    if hashlib.sha256(data).hexdigest() != w["sha256"]:
        return False
    try:
        rec = json.loads(data)
    except ValueError:
        return False
    return _single_run_record(rec) and _planes_clean(bundle)


def _panel_file(rel: Path, own: set[str]) -> bool:
    """A file of a verified own-run page that may name wall data: the manifest, walls.json and the
    planes (their wall metrics). Any other file of the bundle is scanned like the rest."""
    p = rel.parts
    if len(p) < 3 or p[0] not in own or p[1] != "bundle":
        return False
    return (
        p[2] == "manifest.json"
        or p[2].startswith("walls.json")
        or (len(p) > 3 and p[2] == "planes")
    )


def assert_public(site: Path, allow_local: bool = False, panels: bool = True) -> None:
    """The public build holds no study data. Every file of the build is scanned by content: gzip
    parts are joined and decompressed, and any JSON or JS or text file is searched for the
    wall metric names and walls data keys (WALL_KEYS, as quoted keys). A walls.json by name is
    refused too.
    Only a build made with `--with-walls` (allow_local, and it writes LOCAL_MARK) is exempt; a
    marker file does not exempt a public build, and it is refused itself, as is the comparison
    page (any .html that carries COMPARE_MARK, and `wallscompare*` by name). With `panels` (the
    default; the pages made by `--walls-panels`, and the pages of a site that was extended or
    refreshed) the bundle of a page that carries the slack-wall panel of its own single flow run
    (`_own_panel`) may hold wall data (its planes are still checked for ball metrics); every other
    file, and every page whose panel is not verified, is scanned as before. Shipped viewer assets
    and the HDL sources of a bundle are not scanned, and the static html pages (help, guide,
    viewer, which explain the terms) are only checked for COMPARE_MARK."""
    if allow_local:
        return
    own = (
        {p.name for p in site.iterdir() if p.is_dir() and _own_panel(p)}
        if panels and site.is_dir()
        else set()
    )
    groups: dict[Path, list[Path]] = {}
    for f in sorted(p for p in site.rglob("*") if p.is_file()):
        rel = f.relative_to(site)
        if rel.name == LOCAL_MARK or rel.name.startswith("wallscompare"):
            raise SiteError(f"local-only file in a public site: {f}")
        if f.suffix == ".html" and COMPARE_MARK.encode() in f.read_bytes():
            raise SiteError(f"comparison page (study data) in a public site: {f}")
        if _panel_file(rel, own):
            continue  # the verified panel of the page's own run
        if rel.name.startswith("walls.json"):
            raise SiteError(f"slack-wall data in a public site: {f}")
        if (
            f.suffix == ".html"
            or _shipped(site, f)
            or (len(rel.parts) > 2 and rel.parts[1:3] == ("bundle", "hdl"))
        ):
            continue
        m = _PART_RE.match(f.name)
        if m:
            groups.setdefault(f.with_name(m["base"]), []).append(f)
        else:
            groups[f] = [f]
    for key, files in groups.items():
        if _WALL_RE.search(_decoded(files)):
            raise SiteError(f"slack-wall data in a public site: {key}")


def build_one(
    spec: Spec,
    out: Path,
    work: Path,
    bridge: analytics.Bridge | None = None,
    with_walls: bool = False,
    walls_panels: bool = False,
) -> dict[str, Any]:
    raw = work / spec.slug
    man = flows.export_flow(
        spec.flow,
        raw,
        f"{spec.suite}:{spec.design}",
        list(spec.src),
        lef=spec.lef,
        with_walls=with_walls,
        walls_public=walls_panels and not with_walls,
    )
    if spec.note:
        man["note"] = spec.note
        (raw / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    if walls_panels and not with_walls and "walls" not in man:
        print(f"{spec.slug}: no wall panel (no walls/ in the flow, only pass1/walls or none)")
    analytics.analyse_bundle(raw, bridge)
    bench = out / spec.slug
    bench.mkdir(parents=True, exist_ok=True)
    pack_bundle(raw, bench / "bundle")
    luts, ffs = lut_ff_counts(raw)
    asic = man.get("asic")
    if asic:
        std = json.loads((raw / "planes" / "stdcell.json").read_text(encoding="utf-8"))["metrics"]
        luts, ffs = 0, sum(1 for v in std.get("is_ff", []) if v)
    return {
        "target": "asic" if asic else "fpga",
        "cells": man["counts"].get("stdcell", 0),
        "die": f"{asic['die_um'][0]:.0f} x {asic['die_um'][1]:.0f}" if asic else "",
        "slug": spec.slug,
        "suite": spec.suite,
        "design": spec.design,
        "luts": luts,
        "ffs": ffs,
        "what": spec.what,
        "catalogue": spec.catalogue,
        "planes": man["planes"],
    }


def index_html(rows: list[dict[str, Any]], base_url: str, catalogue: str) -> str:
    e = html.escape
    body = []
    for r in rows:
        cat = r["catalogue"] or f"{catalogue}#{r['design']}"
        body.append(
            f'<tr><td><a href="{e(r["slug"])}/">{e(r["design"])}</a></td><td>{e(r["suite"])}</td>'
            f"<td>{e(r.get('target', 'fpga'))}</td>"
            f'<td class="n">{r["luts"] or ""}</td><td class="n">{r["ffs"]}</td>'
            f'<td class="n">{r.get("cells") or ""}</td><td class="n">{e(r.get("die", ""))}</td>'
            f"<td>{e(r['what'])}</td>"
            f'<td><a href="{e(cat)}">Mimir catalogue</a></td></tr>'
        )
    canon = f'<link rel="canonical" href="{e(base_url)}">\n' if base_url else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Heimdall III: benchmarks</title>
{canon}<style>
body{{font:14px/1.45 system-ui,sans-serif;margin:2em auto;max-width:70em;padding:0 1em;color:#222}}
table{{border-collapse:collapse;width:100%}}
th,td{{border-bottom:1px solid #ddd;padding:.35em .6em;text-align:left}}
td.n{{text-align:right}} th{{background:#f3f3f3}}
.nav{{background:#fff6e5;border-left:4px solid #ffb454;padding:.5em .8em}}
</style></head><body>
<h1>Heimdall III <span style="font-size:.5em;color:#888">{version_label()}</span></h1>
<p>The watchman who sees all nine worlds. Each benchmark below is shown as a stack of planes,
from the HDL down to the placed chip; click an object to see its column up to the HDL line.
Rotate with the mouse, press <b>?</b> in a viewer for the help page.
Part of Yggdrasil III; the benchmarks come from the
<a href="{e(catalogue)}">Mimir III catalogue</a>.</p>
<p class="nav"><a href="guide.html"><b>How to use Heimdall</b></a>: worked examples with
screenshots, each with a link that opens the exact view. &nbsp;
<a href="help.html"><b>Help</b></a>: every control, the keys and the deep-link parameters.</p>
<table><thead><tr><th>design</th><th>suite</th><th>target</th><th>LUTs</th><th>FFs</th>
<th>std cells</th><th>die (um)</th><th>what it does</th><th>catalogue</th></tr></thead>
<tbody>
{chr(10).join(body)}
</tbody></table>
</body></html>
"""


_THEAD = re.compile(r"<table><thead>.*?</thead>", re.S)
_OLD_ROW = re.compile(
    r'(<tr><td><a href="[^"]*">[^<]*</a></td><td>[^<]*</td>)'
    r'(<td class="n">\d*</td><td class="n">\d*</td>)'
)
_NEW_HEAD = (
    "<table><thead><tr><th>design</th><th>suite</th><th>target</th><th>LUTs</th><th>FFs</th>\n"
    "<th>std cells</th><th>die (um)</th><th>what it does</th><th>catalogue</th></tr></thead>"
)


def row_html(r: dict[str, Any], catalogue: str) -> str:
    e = html.escape
    cat = r["catalogue"] or f"{catalogue}#{r['design']}"
    return (
        f'<tr><td><a href="{e(r["slug"])}/">{e(r["design"])}</a></td><td>{e(r["suite"])}</td>'
        f"<td>{e(r.get('target', 'fpga'))}</td>"
        f'<td class="n">{r["luts"] or ""}</td><td class="n">{r["ffs"]}</td>'
        f'<td class="n">{r.get("cells") or ""}</td><td class="n">{e(r.get("die", ""))}</td>'
        f'<td>{e(r["what"])}</td><td><a href="{e(cat)}">Mimir catalogue</a></td></tr>'
    )


def extend_index(old: str, rows: list[dict[str, Any]], note: str, catalogue: str) -> str:
    """The index of an earlier site with the target columns added to its rows, the new rows appended
    (sorted) and `note` placed before the navigation line; the rest of the page is kept."""
    text = _THEAD.sub(lambda _m: _NEW_HEAD, old, count=1)
    text = _OLD_ROW.sub(
        lambda m: m[1] + "<td>fpga</td>" + m[2] + '<td class="n"></td><td class="n"></td>', text
    )
    text = re.sub(r"<p class=\"dim\"><b>Update \d+</b>.*?</p>\n", "", text, flags=re.S)
    new = "\n".join(
        row_html(r, catalogue)
        for r in sorted(rows, key=lambda r: (r["suite"], r["cells"], r["design"]))
    )
    text = text.replace("</tbody>", new + "\n</tbody>", 1)
    return text.replace('<p class="nav">', note + '\n<p class="nav">', 1)


def build_site(
    out: Path,
    base_url: str,
    specs: list[Spec],
    catalogue: str = DEFAULT_CATALOGUE,
    extend: Path | None = None,
    note: str = "",
    analyse: bool = True,
    with_walls: bool = False,
    walls_panels: bool = False,
) -> list[dict[str, Any]]:
    """Build the whole site into `out`; benchmarks are exported one at a time. With `extend` (the
    directory of an earlier site) that site is copied first, the specs are added as new pages and
    the index keeps its rows. Slack-wall data (study data) is left out unless `with_walls`; then the
    site is marked local only and must not be deployed (assert_public checks the public build).
    `walls_panels` is the public alternative: each page gets the slack-wall panel of its OWN flow
    run (`walls/` of that flow, run 1 only), and the guard checks it page by page; a flow without
    `walls/` gives a page without a panel. It cannot be combined with `with_walls`."""
    if with_walls and walls_panels:
        raise SiteError("--walls-panels is the public build, --with-walls the local one: not both")
    if extend is not None:
        if (extend / LOCAL_MARK).is_file() and not with_walls:
            raise SiteError(
                f"{extend} is marked {LOCAL_MARK} (it holds slack-wall data): "
                "--extend of it needs --with-walls, and the result stays local"
            )
        if out.exists():
            raise SiteError(f"{out} exists: --extend needs a new directory")
        shutil.copytree(extend, out, symlinks=False)
    out.mkdir(parents=True, exist_ok=True)
    if with_walls:
        (out / LOCAL_MARK).write_text(
            "This site holds slack-wall study data. Do not deploy it.\n", encoding="utf-8"
        )
    aid = copy_assets(out)
    rows: list[dict[str, Any]] = []
    bridge = analytics.find_bridge() if analyse else None
    with tempfile.TemporaryDirectory(prefix="heimdall-site-") as tmp:
        for spec in specs:
            rows.append(build_one(spec, out, Path(tmp), bridge, with_walls, walls_panels))
    rows.sort(key=lambda r: (r["suite"], r["luts"], r["design"]))
    if extend is not None:
        old = (extend / "index.html").read_text(encoding="utf-8")
        (out / "index.html").write_text(extend_index(old, rows, note, catalogue), encoding="utf-8")
    else:
        (out / "index.html").write_text(index_html(rows, base_url, catalogue), encoding="utf-8")
    (out / "help.html").write_text(
        _root_page((WEB / "help.html").read_text(encoding="utf-8"), aid), encoding="utf-8"
    )
    (out / "guide.html").write_text(
        guide_page(
            (WEB / "guide.html").read_text(encoding="utf-8"),
            {r["slug"] for r in rows}
            | ({p.name for p in out.iterdir() if (p / "bundle").is_dir()} if extend else set()),
            aid,
        ),
        encoding="utf-8",
    )
    order.write_order(out, aid)
    write_viewer_pages(out, aid)  # also the pages copied by --extend: they must use the new id
    assert_public(out, allow_local=with_walls)
    return rows


def refresh_site(site: Path, note: str = "") -> int:
    """Bring a built site up to this viewer without re-running any flow: the shared assets (a new
    versioned directory), the
    viewer page of every benchmark, help.html and guide.html are rewritten; the bundles and the
    index rows stay.
    `note` replaces the "Update N" paragraph of the index. Returns the number of pages refreshed.
    The panels of pages built with `--walls-panels` stay (their bundles are not touched); the
    public-site guard runs on the result unless the site is marked local only."""
    local = (site / LOCAL_MARK).is_file()
    assert_public(site, allow_local=local)  # refuse before anything is rewritten
    aid = copy_assets(site)
    pages = sorted(p for p in site.iterdir() if (p / "bundle" / "manifest.json").is_file())
    (site / "help.html").write_text(
        _root_page((WEB / "help.html").read_text(encoding="utf-8"), aid), encoding="utf-8"
    )
    (site / "guide.html").write_text(
        guide_page((WEB / "guide.html").read_text(encoding="utf-8"), {p.name for p in pages}, aid),
        encoding="utf-8",
    )
    idx = site / "index.html"
    text = idx.read_text(encoding="utf-8")
    tag = f'<h1>Heimdall III <span style="font-size:.5em;color:#888">{version_label()}</span></h1>'
    text = re.sub(r"<h1>Heimdall III(?: <span[^>]*>v[^<]*</span>)?</h1>", tag, text, count=1)
    idx.write_text(text, encoding="utf-8")
    order.write_order(site, aid)
    write_viewer_pages(site, aid)
    if note:
        text = idx.read_text(encoding="utf-8")
        text = re.sub(r"<p class=\"dim\"><b>Update \d+</b>.*?</p>\n", "", text, flags=re.S)
        idx.write_text(
            text.replace('<p class="nav">', note + '\n<p class="nav">', 1), encoding="utf-8"
        )
    assert_public(site, allow_local=local)
    return len(pages)
