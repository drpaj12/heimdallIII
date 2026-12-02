import test from "node:test";
import assert from "node:assert/strict";
import { histSvg, headroom, classText, wordRows, wordSourceText, trunkRows, trunkText, ballHue, filterRows, classCounts, classCountsBySource, designCount, axisScale, groupsOf, scatterSvg } from "../../heimdall/web/wallsview.js";

const rec = {
  wall: { class: "tall", h5: 18 }, seeds_routed: 1,
  headroom: { gain2: { E: 9, W: 3, B: 2 }, gain5: { E: 1, W: 1, B: 1 } },
};

test("headroom sentences for 2 and 5 percent", () => {
  assert.deepEqual(headroom(rec), [
    "To gain 2 % of CPD speed up 9 endpoints in 3 HDL words through at least 2 shared LUTs.",
    "To gain 5 % of CPD speed up 1 endpoint in 1 HDL word through at least 1 shared LUT.",
  ]);
  assert.deepEqual(headroom({}), []);
});

test("class text carries the single-run caveat, and the seed median when there are seeds", () => {
  assert.match(classText(rec), /Single run: the class is a flag/);
  const many = { ...rec, seeds_routed: 10, seeds: { wall: { class: "medium", class_runs: { medium: 6, short: 4 } } } };
  assert.match(classText(many), /Over 10 runs the median wall is medium \(6 medium, 4 short\)/);
  assert.doesNotMatch(classText(many), /Single run/);
});

test("histogram marks the bands and counts the bars", () => {
  const svg = histSvg({ counts: [3, 0, 1, ...Array(27).fill(0)], overflow: 5, endpoints: 9 });
  assert.equal((svg.match(/<rect /g) ?? []).length, 3);
  for (const x of [1, 2, 5, 10]) assert.ok(svg.includes(`>${x}%</text>`), String(x));
  assert.equal(histSvg(null), "");
});

test("word rows keep ranked words only", () => {
  const rows = wordRows([{ rank: 1, label: "a.v:3", e2: 1, e5: 2, e10: 3, paths_total: 2, paths: [0, 1] }, { rank: null, label: "x" }]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].paths, 2);
});

test("ball hues differ for neighbours", () => {
  assert.notEqual(Math.round(ballHue(0)), Math.round(ballHue(1)));
  assert.ok(Math.abs(ballHue(1) - ballHue(2)) > 60);
});

test("comparison filters, class counts and scatter", () => {
  const rows = [
    { design: "a", group: "G1", size_class: "small", klass: "tall", h5: 20, break5: 3 },
    { design: "b", group: "G2", size_class: "large", klass: "short", h5: 2, break5: 1 },
    { design: "c", group: "G1", size_class: "", klass: "medium", h5: 5, break5: null },
  ];
  assert.deepEqual(groupsOf(rows), ["G1", "G2"]);
  assert.equal(filterRows(rows, new Set(["G1"]), new Set()).length, 2);
  assert.equal(filterRows(rows, new Set(["G1", "G2"]), new Set(["small"])).length, 2);
  assert.deepEqual(classCounts(rows), { tall: 1, medium: 1, short: 1 });
  const svg = scatterSvg(rows, "h5", "break5", { log: true });
  assert.equal((svg.match(/<circle /g) ?? []).length, 2);
});

test("class counts are per source and designs are counted once", () => {
  const rows = [
    { design: "a", group: "G", source: "s1", klass: "tall" },
    { design: "a", group: "G", source: "s2", klass: "short" },
    { design: "b", group: "G", source: "s1", klass: "tall" },
  ];
  assert.deepEqual(classCountsBySource(rows), { s1: { n: 2, tall: 2, medium: 0, short: 0 }, s2: { n: 1, tall: 0, medium: 0, short: 1 } });
  assert.equal(designCount(rows), 2);
});

test("log axis has no zero tick unless a zero is drawn, and draws it on a floor below the rest", () => {
  const a = axisScale([1, 10, 100], true, 0, 100);
  assert.ok(!a.ticks.includes(0));
  assert.equal(a.zero, false);
  const b = axisScale([0, 1, 10, 100], true, 0, 100);
  assert.ok(b.ticks.includes(0));
  assert.equal(b.zero, true);
  assert.ok(b.px(0) < b.px(1));
  assert.equal(b.px(0), 0);
  const svg = scatterSvg([{ design: "z", h5: 0, break5: 0, klass: "short" }, { design: "y", h5: 10, break5: 2, klass: "tall" }], "h5", "break5", { log: true });
  assert.equal((svg.match(/<circle /g) ?? []).length, 2);
  assert.match(svg, /log; 0 on the axis line/);
});

test("headroom shows the removal gain in its three cases", () => {
  const g = { gain2: { E: 1, W: 1, B: 1 } };
  assert.match(headroom({ headroom: { ...g, removal_gain_pct: null } }).at(-1), /not defined/);
  assert.match(headroom({ headroom: { ...g, removal_gain_pct: 0, removal_gain_note: "a path ties" } }).at(-1), /0 %: a path ties/);
  assert.match(headroom({ headroom: { ...g, removal_gain_pct: 3.456 } }).at(-1), /3\.46 %/);
});

test("word source text says which rule named the words", () => {
  assert.match(wordSourceText({ word_source: { source: "endpoints.tsv", exact: 5, matched: 0 } }), /exact, read from endpoints.tsv of this run \(5 wall endpoints\)/);
  assert.match(wordSourceText({ word_source: { source: "first source span", exact: 0, matched: 4 } }), /matched from the first source span.*no endpoints.tsv/);
  assert.match(wordSourceText({ word_source: { source: "x", exact: 2, matched: 1 } }), /2 wall endpoints exact.*1 matched/);
  assert.equal(wordSourceText({}), "");
});

test("trunk text and rows from trunk.tsv, and the old path-based trunk", () => {
  const exact = {
    trunk_source: "trunk.tsv",
    trunk: { id: "luts:t/a", name: "t/$n1@t.v:3", file_line: "t.v:3", paths: 4, of: 8, share: 0.5, fanout: 2, in_min_cut: true },
    trunk_luts: { "5": [{ rank: 1, id: "luts:t/a", atom: "a", name: "t/$n1@t.v:3", file_line: "t.v:3", paths: 4, share: 0.5, fanout: 2, in_min_cut: true },
      { rank: 2, id: null, atom: "b", name: null, file_line: null, paths: 2, share: 0.25, fanout: 1, in_min_cut: false }] },
  };
  assert.equal(trunkText(exact, "x"), "t/$n1@t.v:3 (t.v:3) is on 4 of 8 wall paths with a LUT (50 %); fan-out 2; it is in one minimum cut (the cut nearest the path starts; other cuts can exist).");
  const rows = trunkRows(exact);
  assert.equal(rows.length, 2);
  assert.deepEqual([rows[1].name, rows[1].cut, rows[1].file_line], ["b", false, ""]);
  const old = { trunk_source: "bundle setup paths", trunk: { id: "luts:t/a", paths: 1, of: 2, share: 0.5 } };
  assert.equal(trunkText(old, "lutname"), "lutname is on 1 of 2 wall paths with a LUT (50 %).");
  assert.deepEqual(trunkRows(old), []);
  assert.equal(trunkText({}, "x"), "");
});
