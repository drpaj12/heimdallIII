"""Slack walls in a bundle: metrics, walls.json, the public-build guard and the comparison page."""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from heimdall import export, flows, serve, site, walls, wallstable

DATA = Path(__file__).resolve().parent / "data"
FLOW = DATA / "flow"
WALLS = DATA / "walls"


def make_flow(root: Path, with_walls: bool = True, bit_endpoint: bool = True) -> Path:
    flow = root / "flow"
    shutil.copytree(FLOW, flow)
    if with_walls:
        shutil.copytree(WALLS, flow / "walls")
    if bit_endpoint:
        rpt = flow / "vpr" / "run" / "report_timing.setup.rpt"
        rpt.write_text(rpt.read_text().replace("out:y.outpad[0]", "out:y[0].outpad[0]"))
    return flow


def export_to(flow: Path, out: Path, with_walls: bool = True) -> dict[str, Any]:
    return export.export_bundle(flow, out, "test:t", [DATA / "src"], with_walls=with_walls)


def plane(out: Path, name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out / "planes" / f"{name}.json").read_text())
    return data


class TestWords(unittest.TestCase):
    def test_word_key(self) -> None:
        where = {"h1": "a.v:7"}
        self.assertEqual(walls.word_key("out:y[3].outpad[0]", where), "out:y")
        self.assertEqual(walls.word_key("q[2].D[0]", where), "reg:q")
        self.assertEqual(walls.word_key("h1.data[0]", where), "stmt:a.v:7")
        self.assertEqual(walls.word_key("out:h1.outpad[0]", where), "padstmt:a.v:7")
        self.assertIsNone(walls.word_key("zz.D[0]", where))

    def test_endpoint_atom(self) -> None:
        self.assertEqual(walls.endpoint_atom("out:y[1].outpad[0]"), ("y[1]", True))
        self.assertEqual(walls.endpoint_atom("h1.D[0]"), ("h1", False))


class TestBundle(unittest.TestCase):
    def test_metrics_and_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "b"
            man = export_to(flow, out)
            names = {m["name"] for m in man["metrics"]}
            self.assertTrue({"wall_member", "wall_word", "trunk", "ball_id", "rho_n"} <= names)
            self.assertEqual(man["walls"]["file"], "walls.json")
            self.assertTrue(man["walls"]["local_only"])
            lut = plane(out, "lut")
            col = dict(zip(lut["ids"], lut["metrics"]["wall_member"], strict=True))
            self.assertEqual(col["luts:t/hl2"], 1.0)
            self.assertEqual(col["luts:t/hl1"], 0.0)
            ball = dict(zip(lut["ids"], lut["metrics"]["ball_id"], strict=True))
            self.assertEqual(ball["luts:t/hl2"], 0.0)
            self.assertIsNone(ball["luts:t/hl1"])
            word = dict(zip(lut["ids"], lut["metrics"]["wall_word"], strict=True))
            self.assertEqual(word["luts:t/hl2"], 1.0)
            tr = dict(zip(lut["ids"], lut["metrics"]["trunk"], strict=True))
            self.assertEqual(tr["luts:t/hl2"], 1.0)
            pl = plane(out, "placed")
            self.assertEqual(
                dict(zip(pl["ids"], pl["metrics"]["wall_member"], strict=True))["placed:hl2"], 1.0
            )
            w = json.loads((out / "walls.json").read_text())
            self.assertEqual(w["wall"]["h5"], 1)
            self.assertEqual(w["words"][0]["word"], "out:y")
            self.assertEqual(w["words"][0]["rank"], 1)
            self.assertEqual(w["words"][0]["paths"], [0])
            self.assertIsNone(w["words"][1]["rank"])
            self.assertEqual(w["trunk"]["id"], "luts:t/hl2")
            self.assertEqual(w["hist"]["endpoints"], 2)
            self.assertEqual(w["hist"]["counts"][0], 1)
            self.assertEqual(w["hist"]["overflow"], 1)
            self.assertEqual(w["balls_in_bundle"], [0])
            self.assertTrue(any("1 of 3" in n for n in w["notes"]))
            self.assertNotIn("word_freq5", json.dumps(w["seeds"]))

    def test_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            export_to(flow, Path(d) / "a")
            export_to(flow, Path(d) / "b")
            self.assertEqual(
                (Path(d) / "a" / "walls.json").read_bytes(),
                (Path(d) / "b" / "walls.json").read_bytes(),
            )

    def test_height_mismatch_is_noted(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            f = flow / "walls" / "walls.json"
            rec = json.loads(f.read_text())
            rec["wall"]["h10"] = 9
            f.write_text(json.dumps(rec))
            out = Path(d) / "b"
            export_to(flow, out)
            notes = json.loads((out / "walls.json").read_text())["notes"]
            self.assertTrue(any(n.startswith("h10:") for n in notes))

    def test_record_caveats_are_noted(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            f = flow / "walls" / "walls.json"
            rec = json.loads(f.read_text())
            rec["report"].update(
                truncated=True,
                saturated_at=[2],
                multi_clock=True,
                clocks=2,
                multi_clock_note="the wall is over all clock domains together",
            )
            rec["failed_seeds"] = [{"seed": 3, "W": 40, "reason": "unroutable"}]
            rec["seeds_requested"] = 3
            rec["name_map"] = False
            rec["headroom"]["removal_gain_pct"] = None
            f.write_text(json.dumps(rec))
            out = Path(d) / "b"
            export_to(flow, out)
            w = json.loads((out / "walls.json").read_text())
            text = " ".join(w["notes"])
            self.assertIn("lower bounds", text)
            self.assertIn("all clock domains", text)
            self.assertIn("1 of 3 requested seeds", text)
            self.assertIn("no name map", text)
            self.assertEqual(w["failed_seeds"][0]["seed"], 3)
            self.assertTrue(w["headroom"]["removal_gain_pct"] is None)
            self.assertIn("removal_gain_pct", w["headroom"])

    def test_default_export_has_no_walls(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "b"
            man = export.export_bundle(flow, out, "test:t", [DATA / "src"])
            self.assertNotIn("walls", man)
            self.assertFalse((out / "walls.json").exists())
            out2 = Path(d) / "c"
            man2 = flows.export_flow(flow, out2, "test:t", [DATA / "src"])
            self.assertNotIn("walls", man2)

    def test_no_walls_dir_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d), with_walls=False)
            out = Path(d) / "b"
            man = export_to(flow, out)
            self.assertNotIn("walls", man)
            self.assertFalse((out / "walls.json").exists())
            self.assertFalse({"wall_member", "ball_id"} & {m["name"] for m in man["metrics"]})

    def test_opt_out(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "b"
            man = export_to(flow, out, with_walls=False)
            self.assertNotIn("walls", man)
            self.assertFalse((out / "walls.json").exists())

    def test_bad_record(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            (flow / "walls" / "walls.json").write_text("{}")
            with self.assertRaises(walls.WallsError):
                walls.load(flow)


EXACT = DATA / "walls_exact"


def add_exact(flow: Path) -> None:
    """endpoints.tsv and trunk.tsv in the flow's walls/; walls.tsv then ranks the exact word."""
    for f in EXACT.iterdir():
        shutil.copy(f, flow / "walls" / f.name)
    tsv = flow / "walls" / "walls.tsv"
    tsv.write_text(
        "word\tlabel\tendpoints_2pct\tendpoints_5pct\tendpoints_10pct\tluts_5pct\n"
        "out:y\toutput y\t0\t0\t1\t0\nstmt:t.v:3\tt.v:3\t1\t1\t1\t1\n"
    )


class TestExact(unittest.TestCase):
    def test_words_and_trunk_come_from_the_files(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            add_exact(flow)
            out = Path(d) / "b"
            export_to(flow, out)
            w = json.loads((out / "walls.json").read_text())
            self.assertEqual(
                w["word_source"],
                {"source": "endpoints.tsv", "exact": 1, "matched": 0, "file": True},
            )
            self.assertEqual(w["words"][0]["word"], "stmt:t.v:3")
            self.assertEqual(w["words"][0]["paths"], [0])
            self.assertEqual(w["trunk_source"], "trunk.tsv")
            self.assertTrue(w["trunk_file"])
            self.assertEqual(w["trunk"]["id"], "luts:t/hl1")
            self.assertEqual(w["trunk"]["file_line"], "t.v:3")
            self.assertEqual(w["trunk"]["fanout"], 2)
            self.assertTrue(w["trunk"]["in_min_cut"])
            self.assertEqual([t["rank"] for t in w["trunk_luts"]["5"]], [1, 2, 3])
            self.assertFalse(w["trunk_luts"]["5"][1]["in_min_cut"])
            self.assertEqual(w["trunk_luts"]["2"][0]["atom"], "hl1")
            lut = plane(out, "lut")
            tr = dict(zip(lut["ids"], lut["metrics"]["trunk"], strict=True))
            self.assertEqual((tr["luts:t/hl1"], tr["luts:t/hl2"]), (1.0, 0.0))
            rk = dict(zip(lut["ids"], lut["metrics"]["trunk_rank"], strict=True))
            self.assertEqual((rk["luts:t/hl1"], rk["luts:t/hl2"]), (1.0, 2.0))
            word = dict(zip(lut["ids"], lut["metrics"]["wall_word"], strict=True))
            self.assertEqual(word["luts:t/hl2"], 1.0)
            self.assertTrue(any("differs" in n for n in w["notes"]))

    def test_old_run_falls_back_and_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "b"
            man = export_to(flow, out)
            w = json.loads((out / "walls.json").read_text())
            self.assertEqual(w["word_source"]["source"], "first source span")
            self.assertEqual(w["word_source"]["exact"], 0)
            self.assertEqual(w["trunk_source"], "bundle setup paths")
            self.assertFalse(w["trunk_file"])
            self.assertEqual(w["trunk_luts"], {})
            self.assertEqual(w["trunk"]["id"], "luts:t/hl2")
            lut = plane(out, "lut")
            self.assertNotIn("trunk_rank", lut["metrics"])
            self.assertNotIn("trunk_rank", {m["name"] for m in man["metrics"]})

    def test_endpoint_missing_from_the_file_uses_the_span_match(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            add_exact(flow)
            (flow / "walls" / "endpoints.tsv").write_text(
                "endpoint\tpad\trel_slack_pct\tslack_ns\tword\tlabel\n"
                "other[0]\t1\t0.0\t-0.5\tout:other\tother\n"
            )
            out = Path(d) / "b"
            export_to(flow, out)
            w = json.loads((out / "walls.json").read_text())
            self.assertEqual(w["word_source"]["exact"], 0)
            self.assertEqual(w["word_source"]["matched"], 1)

    def test_pad_and_register_of_one_atom_are_two_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            add_exact(flow)
            (flow / "walls" / "endpoints.tsv").write_text(
                "endpoint\tpad\trel_slack_pct\tslack_ns\tword\tlabel\n"
                "q[0]\t1\t0.0\t-0.5\tout:q\toutput q\n"
                "q[0]\t0\t1.0\t-0.4\treg:q\tregister q\n"
            )
            data = walls.load(flow)
            assert data is not None
            self.assertEqual(set(data.endpoints), {("q[0]", True), ("q[0]", False)})
            exact = {k: r["word"] for k, r in data.endpoints.items()}
            used: dict[str, set[tuple[str, bool]]] = {"exact": set(), "matched": set()}
            self.assertEqual(walls._word_of_path("out:q[0].outpad[0]", {}, exact, used), "out:q")
            self.assertEqual(walls._word_of_path("q[0].D[0]", {}, exact, used), "reg:q")
            self.assertEqual(len(used["exact"]), 2)

    def test_header_only_trunk_and_unmatched_endpoints_are_told_apart(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            add_exact(flow)
            (flow / "walls" / "trunk.tsv").write_text(
                "x\trank\tatom\tprov_name\tfile_line\tpaths_through\tshare\tfanout\tin_min_cut\n"
            )
            (flow / "walls" / "endpoints.tsv").write_text(
                "endpoint\tpad\trel_slack_pct\tslack_ns\tword\tlabel\n"
                "other[0]\t1\t0.0\t-0.5\tout:other\toutput other\n"
            )
            out = Path(d) / "b"
            export_to(flow, out)
            w = json.loads((out / "walls.json").read_text())
            self.assertTrue(w["trunk_file"])
            self.assertEqual(w["trunk_source"], "bundle setup paths")
            self.assertEqual(w["word_source"]["source"], "first source span")
            self.assertTrue(w["word_source"]["file"])

    def test_trunk_atom_not_in_bundle_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            add_exact(flow)
            t = flow / "walls" / "trunk.tsv"
            t.write_text(t.read_text().replace("hl1", "gone").replace("hl2", "gone2"))
            out = Path(d) / "b"
            export_to(flow, out)
            w = json.loads((out / "walls.json").read_text())
            self.assertEqual(w["trunk_source"], "bundle setup paths")
            self.assertEqual(w["trunk"]["id"], "luts:t/hl2")
            self.assertTrue(any("not in the bundle" in n for n in w["notes"]))


class TestPublicGuard(unittest.TestCase):
    def test_public_site_has_no_wall_data(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "site"
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            site.build_site(out, "", [spec], analyse=False)
            self.assertEqual(list(out.glob("**/walls.json*")), [])
            self.assertNotIn('"walls"', (out / "micro-t" / "bundle" / "manifest.json").read_text())
            self.assertFalse((out / site.LOCAL_MARK).exists())
            site.assert_public(out)

    def test_guard_catches_planted_data(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d), with_walls=False)
            out = Path(d) / "site"
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            site.build_site(out, "", [spec], analyse=False)
            (out / "micro-t" / "bundle" / "walls.json.gz.000").write_bytes(b"x")
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def _public(self, d: str) -> Path:
        flow = make_flow(Path(d), with_walls=False)
        out = Path(d) / "site"
        spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
        site.build_site(out, "", [spec], analyse=False)
        return out

    def test_guard_catches_leak_in_plane_part(self) -> None:
        import gzip

        with tempfile.TemporaryDirectory() as d:
            out = self._public(d)
            bundle = out / "micro-t" / "bundle"
            part = sorted(bundle.glob("planes/lut.json.gz.*"))[0]
            blob = gzip.decompress(
                b"".join(p.read_bytes() for p in sorted(bundle.glob("planes/lut.json.gz.*")))
            )
            data = json.loads(blob)
            data["metrics"] = {"wall_member": [1.0]}
            for p in bundle.glob("planes/lut.json.gz.*"):
                p.write_bytes(b"")
            part.write_bytes(gzip.compress(json.dumps(data).encode()))
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_guard_catches_leak_in_manifest_metrics_and_js(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out = self._public(d)
            mf = out / "micro-t" / "bundle" / "manifest.json"
            man = json.loads(mf.read_text())
            man["metrics"].append({"name": "cruciality", "plane": "lut"})
            mf.write_text(json.dumps(man))
            with self.assertRaises(site.SiteError):
                site.assert_public(out)
            mf.write_text(json.dumps({**man, "metrics": []}))
            site.assert_public(out)
            (out / "extra.js").write_text('const x = {"rho_n": [0.5]};')
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_marker_does_not_exempt_a_public_build(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out = self._public(d)
            (out / site.LOCAL_MARK).write_text("local")
            (out / "micro-t" / "bundle" / "extra.json").write_text('{"trunk": 1}')
            with self.assertRaises(site.SiteError):
                site.assert_public(out)
            site.assert_public(out, allow_local=True)

    def test_extend_of_marked_site_is_refused_without_walls(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            old = Path(d) / "old"
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            site.build_site(old, "", [spec], analyse=False, with_walls=True)
            spec2 = site.Spec("micro", "u", flow, (DATA / "src",), "x")
            with self.assertRaises(site.SiteError):
                site.build_site(Path(d) / "new", "", [spec2], analyse=False, extend=old)
            self.assertFalse((Path(d) / "new").exists())
            site.build_site(
                Path(d) / "new2", "", [spec2], analyse=False, extend=old, with_walls=True
            )

    def test_local_build_is_marked(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "site"
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            site.build_site(out, "", [spec], analyse=False, with_walls=True)
            self.assertTrue((out / site.LOCAL_MARK).is_file())
            self.assertTrue(list(out.glob("micro-t/bundle/walls.json*")))


class TestPanels(unittest.TestCase):
    """`--walls-panels`: the wall panel of a page's own flow run is public, nothing else is."""

    def _site(self, d: str, walls_panels: bool = False) -> tuple[Path, Path]:
        flow = make_flow(Path(d))
        out = Path(d) / "site"
        spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
        site.build_site(out, "", [spec], analyse=False, walls_panels=walls_panels)
        return out, flow

    def test_panel_is_built_and_passes_the_guard(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            bundle = out / "micro-t" / "bundle"
            man = json.loads((bundle / "manifest.json").read_text())
            self.assertFalse(man["walls"]["local_only"])
            self.assertTrue(man["walls"]["own_run"])
            self.assertEqual(man["walls"]["dir"], "walls")
            self.assertTrue(list(bundle.glob("walls.json.gz.*")))
            self.assertFalse((out / site.LOCAL_MARK).exists())
            self.assertEqual(list(out.glob("**/wallscompare*")), [])
            site.assert_public(out)

    def test_panel_is_one_run_without_the_seed_data(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            import gzip

            bundle = out / "micro-t" / "bundle"
            blob = b"".join(p.read_bytes() for p in sorted(bundle.glob("walls.json.gz.*")))
            w = json.loads(gzip.decompress(blob))
            self.assertEqual((w["label"], w["seeds_routed"], w["seeds"]), ("single run", 1, None))
            self.assertFalse(w["has_luts"])
            self.assertEqual(w["balls_in_bundle"], [])
            self.assertEqual(w["failed_seeds"], [])
            lut = json.loads(
                gzip.decompress(
                    b"".join(p.read_bytes() for p in sorted(bundle.glob("planes/lut.json.gz.*")))
                )
            )
            self.assertIn("wall_member", lut["metrics"])
            self.assertNotIn("ball_id", lut["metrics"])

    def test_ten_seed_flow_gives_no_per_seed_or_ball_content(self) -> None:
        import gzip

        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            wj = flow / "walls" / "walls.json"
            rec = json.loads(wj.read_text())
            rec["channel_width"] = {"mode": "fixed", "per_seed": [64] * 10}
            rec["seeds_requested"] = rec["seeds_routed"] = 10
            rec["failed_seeds"] = [{"seed": 3, "why": "unroutable"}]
            rec["seeds"]["runs"] = 10
            rec["luts"] = {"x": 1}
            rec["balls"] = [[1, 2]]
            wj.write_text(json.dumps(rec))
            out = Path(d) / "site"
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            site.build_site(out, "", [spec], analyse=False, walls_panels=True)
            bundle = out / "micro-t" / "bundle"
            blob = b"".join(p.read_bytes() for p in sorted(bundle.glob("walls.json.gz.*")))
            text = gzip.decompress(blob).decode()
            w = json.loads(text)
            self.assertIsNone(w["seeds"])
            for k in ("balls", "luts"):
                self.assertNotIn(k, w)
            self.assertNotIn("per_seed", text)
            self.assertEqual(w["channel_width"], {"mode": "fixed"})
            self.assertEqual((w["seeds_routed"], w["failed_seeds"]), (1, []))
            site.assert_public(out)

    def test_no_panel_is_said(self) -> None:
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d), with_walls=False)
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                site.build_site(Path(d) / "s", "", [spec], analyse=False, walls_panels=True)
            self.assertIn("micro-t: no wall panel", buf.getvalue())

    def test_comparison_page_is_refused_under_any_name(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            page = Path(d) / "elsewhere.html"
            rows = [
                wallstable.row_of_record(
                    json.loads((WALLS / "walls.json").read_text()), "t", "g", 1
                )
            ]
            wallstable.write_page(page, rows)
            self.assertIn(site.COMPARE_MARK, page.read_text())
            for rel in ("walls.html", "micro-t/compare.html", "_assets/x/y.html"):
                dst = out / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(page.read_text())
                with self.assertRaises(site.SiteError, msg=rel):
                    site.assert_public(out)
                dst.write_text("<html></html>")
            site.assert_public(out)

    def test_ball_metrics_in_planes_of_a_verified_page_are_refused(self) -> None:
        import gzip

        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            bundle = out / "micro-t" / "bundle"
            parts = sorted(bundle.glob("planes/lut.json.gz.*"))
            data = json.loads(gzip.decompress(b"".join(p.read_bytes() for p in parts)))
            n = len(data["ids"])
            data["metrics"]["rho_n"] = [0.5] * n
            for p in parts[1:]:
                p.write_bytes(b"")
            parts[0].write_bytes(gzip.compress(json.dumps(data).encode()))
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_multi_seed_shape_in_a_verified_record_is_refused(self) -> None:
        import gzip

        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            bundle = out / "micro-t" / "bundle"
            parts = sorted(bundle.glob("walls.json.gz.*"))
            w = json.loads(gzip.decompress(b"".join(p.read_bytes() for p in parts)))
            w["seeds"] = {"runs": 3}
            raw = json.dumps(w).encode()
            for p in parts[1:]:
                p.write_bytes(b"")
            parts[0].write_bytes(gzip.compress(raw))
            mf = bundle / "manifest.json"
            man = json.loads(mf.read_text())
            man["walls"]["sha256"] = __import__("hashlib").sha256(raw).hexdigest()
            mf.write_text(json.dumps(man))
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_manifest_part_names_with_a_separator_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            mf = out / "micro-t" / "bundle" / "manifest.json"
            man = json.loads(mf.read_text())
            man["parts"]["walls.json"] = ["../bundle/" + n for n in man["parts"]["walls.json"]]
            mf.write_text(json.dumps(man))
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_refresh_refuses_before_rewriting(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d)
            (out / "micro-t" / "bundle" / "walls.json.gz.000").write_bytes(b"x")
            before = (out / "help.html").read_text() + "stale"
            (out / "help.html").write_text(before)
            with self.assertRaises(site.SiteError):
                site.refresh_site(out)
            self.assertEqual((out / "help.html").read_text(), before)

    def test_default_build_still_has_no_panel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d)
            self.assertEqual(list(out.glob("**/walls.json*")), [])

    def test_pass1_walls_give_no_panel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d), with_walls=False)
            shutil.copytree(WALLS, flow / "pass1" / "walls")
            out = Path(d) / "site"
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            site.build_site(out, "", [spec], analyse=False, walls_panels=True)
            self.assertEqual(list(out.glob("**/walls.json*")), [])

    def test_local_and_public_options_exclude_each_other(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            spec = site.Spec("micro", "t", flow, (DATA / "src",), "x")
            with self.assertRaises(site.SiteError):
                site.build_site(
                    Path(d) / "s", "", [spec], analyse=False, with_walls=True, walls_panels=True
                )

    def test_local_marker_and_comparison_page_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            (out / site.LOCAL_MARK).write_text("local")
            with self.assertRaises(site.SiteError):
                site.assert_public(out)
            (out / site.LOCAL_MARK).write_text("")
            site.assert_public(out, allow_local=True)
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            (out / "wallscompare.html").write_text("<html></html>")
            with self.assertRaises(site.SiteError):
                site.assert_public(out)
            (out / "wallscompare.html").write_text("x")

    def test_data_not_from_the_own_run_is_refused(self) -> None:
        import gzip

        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            bundle = out / "micro-t" / "bundle"
            parts = sorted(bundle.glob("walls.json.gz.*"))
            # a walls.json from another source (hash differs): the page loses its exemption
            parts[0].write_bytes(gzip.compress(json.dumps({"wall": {}, "x": 1}).encode()))
            for p in parts[1:]:
                p.write_bytes(b"")
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_manifest_flags_are_checked(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            mf = out / "micro-t" / "bundle" / "manifest.json"
            man = json.loads(mf.read_text())
            for key, bad in (("local_only", True), ("own_run", False), ("dir", "pass1/walls")):
                m2 = json.loads(json.dumps(man))
                m2["walls"][key] = bad
                mf.write_text(json.dumps(m2))
                with self.assertRaises(site.SiteError, msg=key):
                    site.assert_public(out)
            m3 = json.loads(json.dumps(man))
            del m3["walls"]["sha256"]
            mf.write_text(json.dumps(m3))
            with self.assertRaises(site.SiteError):
                site.assert_public(out)
            mf.write_text(json.dumps(man))
            site.assert_public(out)

    def test_other_bundle_files_and_other_pages_stay_scanned(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            extra = out / "micro-t" / "bundle" / "extra.json"
            extra.write_text('{"rho_n": [1]}')
            with self.assertRaises(site.SiteError):
                site.assert_public(out)
            extra.write_text("{}")
            other = out / "other"
            other.mkdir()
            (other / "x.json").write_text('{"trunk": 1}')
            with self.assertRaises(site.SiteError):
                site.assert_public(out)

    def test_strict_mode_refuses_panels(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d, walls_panels=True)
            with self.assertRaises(site.SiteError):
                site.assert_public(out, panels=False)

    def test_extend_and_refresh_keep_the_panel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, flow = self._site(d, walls_panels=True)
            spec2 = site.Spec("micro", "u", flow, (DATA / "src",), "y")
            new = Path(d) / "new"
            site.build_site(new, "", [spec2], analyse=False, extend=out)
            self.assertEqual(list(new.glob("micro-t/bundle/walls.json*")) != [], True)
            self.assertEqual(list(new.glob("micro-u/bundle/walls.json*")), [])
            site.refresh_site(new)
            self.assertTrue(list(new.glob("micro-t/bundle/walls.json*")))

    def test_extend_with_panels_for_the_new_pages(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, flow = self._site(d)
            spec2 = site.Spec("micro", "u", flow, (DATA / "src",), "y")
            new = Path(d) / "new"
            site.build_site(new, "", [spec2], analyse=False, extend=out, walls_panels=True)
            self.assertEqual(list(new.glob("micro-t/bundle/walls.json*")), [])
            self.assertTrue(list(new.glob("micro-u/bundle/walls.json*")))

    def test_refresh_refuses_unverified_wall_data(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out, _ = self._site(d)
            (out / "micro-t" / "bundle" / "walls.json.gz.000").write_bytes(b"x")
            with self.assertRaises(site.SiteError):
                site.refresh_site(out)


class TestPage(unittest.TestCase):
    def test_rows_from_flow_and_records(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            rows = wallstable.collect([f"grp:des={flow}"])
            self.assertEqual(len(rows), 1)
            r = rows[0]
            self.assertEqual((r["design"], r["group"], r["runs"], r["h5"]), ("des", "grp", 3, 1.0))
            self.assertEqual(r["klass"], "short")
            again = wallstable.collect([str(flow / "walls" / "walls.json")], "g2")
            self.assertEqual(again[0]["group"], "g2")

    def test_aggregate_rows_and_page(self) -> None:
        agg = [
            {
                "design": "x",
                "group": "G",
                "size_class": "small",
                "luts": 10,
                "run": "30 placements",
                "wall": {"h5": 12.0, "klass": "tall"},
                "provenance": {"words5": 2.0},
                "balls": {"break5": 3.0, "count": 2},
            }
        ]
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "rows.json"
            src.write_text(json.dumps(agg))
            rows = wallstable.collect([str(src)])
            self.assertEqual((rows[0]["h5"], rows[0]["break5"], rows[0]["runs"]), (12.0, 3.0, 30))
            out = Path(d) / "cmp.html"
            wallstable.write_page(out, rows)
            text = out.read_text()
            self.assertIn("LOCAL ONLY", text)
            self.assertIn('name="robots" content="noindex"', text)
            self.assertNotIn("@@", text)
            self.assertNotIn("export const", text)
            self.assertIn('"design": "x"', text)

    def test_refuses_a_public_site_directory(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "_assets").mkdir()
            with self.assertRaises(wallstable.TableError):
                wallstable.write_page(Path(d) / "cmp.html", [])
            (Path(d) / site.LOCAL_MARK).write_text("local")
            wallstable.write_page(Path(d) / "cmp.html", [])

    def test_refuses_anywhere_inside_a_built_site(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "_assets").mkdir()
            deep = Path(d) / "a" / "b"
            deep.mkdir(parents=True)
            with self.assertRaises(wallstable.TableError):
                wallstable.write_page(deep / "cmp.html", [])
            (Path(d) / "m").mkdir()
            (Path(d) / "m" / "manifest.json").write_text("{}")
            with self.assertRaises(wallstable.TableError):
                wallstable.write_page(Path(d) / "m" / "cmp.html", [])

    def test_single_run_aliases_and_derived_class(self) -> None:
        one = {
            "design": "x", "group": "G", "source": "s", "run": "1",
            "wall": {"h5": 12, "h10": 20, "d10": 3.5},
            "provenance": {"W2": 1, "W5": 3, "Wc5": 4, "bitsym5": 0.5},
            "balls": {"cut2": 1, "cut5": 2, "trunk5": 0.5},
        }  # fmt: skip
        r = wallstable.row_of_aggregate(one)
        self.assertEqual((r["break2"], r["break5"], r["d10_pct"]), (1, 2, 3.5))
        self.assertEqual((r["words2"], r["words5"], r["cell_words5"]), (1, 3, 4))
        self.assertEqual((r["bit_symmetric5"], r["bits_per_word5"], r["klass"]), (0.5, 4.0, "tall"))
        self.assertEqual(r["runs"], 1)
        for h5, k in ((3, "short"), (4, "medium"), (9, "medium"), (10, "tall")):
            self.assertEqual(wallstable.class_of(h5), k)

    def test_runs_of_one_design_and_source_are_one_row(self) -> None:
        def run(n: int, h5: int, src: str = "s1") -> dict[str, Any]:
            return {"design": "x", "group": "G", "source": src, "run": str(n), "wall": {"h5": h5}}

        runs = [run(1, 2), run(2, 12), run(3, 20), run(1, 2, "s2")]
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "rows.json"
            src.write_text(json.dumps(runs))
            rows = wallstable.collect([str(src)])
            self.assertEqual(len(rows), 2)
            by = {r["source"]: r for r in rows}
            self.assertEqual((by["s1"]["runs"], by["s1"]["h5"], by["s1"]["klass"]), (3, 12, "tall"))
            self.assertEqual((by["s2"]["runs"], by["s2"]["klass"]), (1, "short"))

    def test_pass1_walls_are_read_when_walls_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d), with_walls=False)
            shutil.copytree(WALLS, flow / "pass1" / "walls")
            data = walls.load(flow)
            assert data is not None
            self.assertEqual(data.where, "pass1/walls")
            out = Path(d) / "b"
            man = export_to(flow, out)
            self.assertEqual(man["walls"]["dir"], "pass1/walls")
            w = json.loads((out / "walls.json").read_text())
            self.assertTrue(any("pass1/walls" in n for n in w["notes"]))
            rows = wallstable.collect([str(flow)])
            self.assertEqual(rows[0]["dir"], "pass1/walls")
            (flow / "walls").mkdir()
            shutil.copy(WALLS / "walls.json", flow / "walls" / "walls.json")
            again = walls.load(flow)
            assert again is not None
            self.assertEqual(again.where, "walls")

    def test_no_data(self) -> None:
        with tempfile.TemporaryDirectory() as d, self.assertRaises(wallstable.TableError):
            wallstable.collect([d])


class TestHelpAndViewer(unittest.TestCase):
    def test_help_defines_the_terms(self) -> None:
        text = (serve.WEB / "help.html").read_text()
        self.assertIn('id="walls"', text)
        for term in ("Slack wall", "Wall height", "Critical ball", "Trunk", "Break size"):
            self.assertIn(term, text)
        for doi in ("10.1109/DAC.2002.1012594", "10.1287/opre.11.5.839", "10.1057/jors.1992.50"):
            self.assertIn(doi, text)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "needs playwright and chromium")
    def test_panel_loads_and_word_click_works(self) -> None:
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("shot", root / "tools" / "shot.py")
        assert spec is not None and spec.loader is not None
        shot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shot)
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            out = Path(d) / "b"
            export_to(flow, out)
            results: list[Any] = []
            errors = shot.shoot(
                out,
                Path(d) / "s.png",
                "@ball",
                "",
                evals=[
                    "window.__o3viz.showWord(1)",
                    "[document.getElementById('wallsec').style.display,"
                    " document.querySelectorAll('#wallwords tr[data-rank]').length,"
                    " window.__o3viz.S.brush.size]",
                ],
                results=results,
            )
            self.assertEqual(errors, [])
            self.assertEqual(results[-1][0], "")
            self.assertEqual(results[-1][1], 1)
            self.assertGreater(results[-1][2], 0)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "needs playwright and chromium")
    def test_panel_names_the_exact_trunk_and_words(self) -> None:
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("shot", root / "tools" / "shot.py")
        assert spec is not None and spec.loader is not None
        shot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shot)
        with tempfile.TemporaryDirectory() as d:
            flow = make_flow(Path(d))
            add_exact(flow)
            out = Path(d) / "b"
            export_to(flow, out)
            results: list[Any] = []
            errors = shot.shoot(
                out,
                Path(d) / "s.png",
                "",
                "",
                evals=["document.getElementById('wallbody').innerText"],
                results=results,
            )
            self.assertEqual(errors, [])
            text = results[-1]
            self.assertIn("exact: trunk.tsv of this run", text)
            self.assertIn("t/$n5@t.v:3", text)
            self.assertIn("one minimum cut", text)
            self.assertIn("exact, read from endpoints.tsv", text)


if __name__ == "__main__":
    unittest.main()
