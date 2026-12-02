// Slack walls and critical balls: pure helpers of the viewer panel and of the comparison page
// (no DOM, no imports: `heimdall walls-page` inlines this file). Definitions: help.html.

export const CLASSES = ["tall", "medium", "short"];
export const CLASS_COL = { tall: "#e5484d", medium: "#ffb454", short: "#5fa8ff" };
export const BAND_COL = { 1: "#ff6b6b", 2: "#ff9f1c", 5: "#ffd166", 10: "#8fc1ff" };

export const escW = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
export const fmtW = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "n/a" : Number.isInteger(v) ? String(v) : Number(v).toFixed(d));

// golden-angle hue per ball number: neighbours differ a lot
export const ballHue = (id) => (id * 137.508) % 360;
export const ballCss = (id) => `hsl(${ballHue(id).toFixed(0)},75%,55%)`;

// endpoint slack histogram: 1 % bins of the relative slack (% of CPD), the rest in one last bar; the wall
// bands are drawn as vertical lines (a count is the endpoints in the bin)
export function histSvg(hist, bands = [1, 2, 5, 10], w = 300, h = 120) {
  if (!hist || !hist.counts) return "";
  const n = hist.counts.length, bars = [...hist.counts, hist.overflow ?? 0];
  const top = Math.max(1, ...bars), L = 30, B = 18, pw = w - L - 6, ph = h - B - 6;
  const bw = pw / bars.length, y = (c) => 6 + ph * (1 - c / top);
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="endpoint slack histogram">`;
  bars.forEach((c, i) => {
    if (c > 0) s += `<rect x="${(L + i * bw).toFixed(1)}" y="${y(c).toFixed(1)}" width="${Math.max(bw - 1, 1).toFixed(1)}" height="${(ph * c / top).toFixed(1)}" fill="${i === n ? "#6d7f99" : "#8fc1ff"}"><title>${i === n ? "beyond " + n : i + " to " + (i + 1)} % of CPD: ${c} endpoint${c === 1 ? "" : "s"}</title></rect>`;
  });
  let k = 0;
  for (const x of bands) {
    if (x > n) continue;
    const ly = 16 + (k++ % 2) * 11;
    const px = (L + x * bw).toFixed(1);
    s += `<line x1="${px}" x2="${px}" y1="6" y2="${6 + ph}" stroke="${BAND_COL[x] ?? "#fff"}" stroke-dasharray="3 2"/><text x="${(Number(px) + 2).toFixed(1)}" y="${ly}" font-size="10" fill="${BAND_COL[x] ?? "#fff"}">${x}%</text>`;
  }
  s += `<line x1="${L}" x2="${w - 6}" y1="${6 + ph}" y2="${6 + ph}" stroke="#6d7f99"/><text x="${L - 3}" y="14" font-size="10" fill="#8b96a3" text-anchor="end">${top}</text><text x="${L - 3}" y="${6 + ph}" font-size="10" fill="#8b96a3" text-anchor="end">0</text>`;
  s += `<text x="${w - 6}" y="${h - 4}" font-size="10" fill="#8b96a3" text-anchor="end">slack above the worst, % of CPD</text></svg>`;
  return s;
}

// "To gain x % of CPD speed up E endpoints in W HDL words through at least B shared LUTs", x = 2 and 5
export function headroom(rec) {
  const hd = rec?.headroom;
  if (!hd) return [];
  const out = [2, 5].filter((x) => hd[`gain${x}`]).map((x) => {
    const g = hd[`gain${x}`];
    return `To gain ${x} % of CPD speed up ${g.E} endpoint${g.E === 1 ? "" : "s"} in ${g.W} HDL word${g.W === 1 ? "" : "s"} through at least ${g.B} shared LUT${g.B === 1 ? "" : "s"}.`;
  });
  if ("removal_gain_pct" in hd) {
    const r = hd.removal_gain_pct;
    if (r === null || r === undefined) out.push("Removal gain: not defined (every listed path shares a LUT with the worst path).");
    else if (r === 0) out.push("Removal gain 0 %: " + (hd.removal_gain_note || "another path ties with the worst path, so removing it alone gains nothing."));
    else out.push(`Removal gain: CPD would fall by ${Number(r).toFixed(2)} % if the worst path alone were removed.`);
  }
  return out;
}

// the class with its caveat: one run is a flag, the median over seeds is the better statement
export function classText(rec) {
  if (!rec) return "";
  const k = rec.wall.class, runs = rec.seeds_routed ?? 1;
  let t = `Class ${k} (h5 = ${rec.wall.h5} endpoints; tall is 10 or more, medium 4 to 9, short 3 or fewer).`;
  if (runs <= 1) return t + " Single run: the class is a flag, not a measurement; use 5 runs for the number and 10 for the class.";
  const sw = rec.seeds?.wall;
  if (sw?.class) t += ` Over ${runs} runs the median wall is ${sw.class}` + (sw.class_runs ? " (" + Object.entries(sw.class_runs).map(([c, n]) => `${n} ${c}`).join(", ") + ")" : "") + ".";
  return t;
}

// which rule named the wall words: the exact words of endpoints.tsv (one run), or the older match of the first source span
export function wordSourceText(rec) {
  const ws = rec?.word_source;
  if (!ws) return "";
  if (ws.source === "endpoints.tsv") return `Wall words: exact, read from endpoints.tsv of this run (${ws.exact} wall endpoint${ws.exact === 1 ? "" : "s"}).`;
  if (ws.exact > 0) return `Wall words: ${ws.exact} wall endpoint${ws.exact === 1 ? "" : "s"} exact from endpoints.tsv, ${ws.matched} matched from the first source span of the endpoint.`;
  if (ws.file) return `Wall words: matched from the first source span of each endpoint (endpoints.tsv of this run holds none of the wall endpoints of the bundle).`;
  return `Wall words: matched from the first source span of each endpoint (this run has no endpoints.tsv; a run made with an Odin III that writes endpoints.tsv names them exactly).`;
}

// the trunk LUTs of trunk.tsv at 5 %: HDL name, file:line, share of wall paths, fan-out and the one minimum cut
export function trunkRows(rec, n = 3) {
  const rows = rec?.trunk_luts?.["5"] ?? [];
  return rows.slice(0, n).map((t) => ({
    rank: t.rank, id: t.id, name: t.name || t.atom, file_line: t.file_line || "", paths: t.paths,
    share: t.share, fanout: t.fanout, cut: !!t.in_min_cut,
  }));
}

// one sentence for the trunk: name and HDL line when the run has trunk.tsv, else the share only
export function trunkText(rec, lutName) {
  const tr = rec?.trunk;
  if (!tr) return "";
  const name = tr.name || lutName || tr.id, at = tr.file_line ? ` (${tr.file_line})` : "";
  let t = `${name}${at} is on ${tr.paths} of ${rec.trunk_source === "trunk.tsv" && tr.of > 5000 ? "about " : ""}${tr.of} wall paths with a LUT (${fmtW(100 * tr.share, 0)} %)`;
  if (rec.trunk_source === "trunk.tsv") t += `; fan-out ${tr.fanout}` + (tr.in_min_cut ? "; it is in one minimum cut (the cut nearest the path starts; other cuts can exist)" : "");
  return t + ".";
}

// one line per wall word: rank, where it is in the HDL, endpoints in the 2, 5 and 10 % walls, share of runs
export function wordRows(words) {
  return (words ?? []).filter((w) => w.rank).map((w) => ({
    rank: w.rank, label: w.label, file: w.file, line: w.line, e2: w.e2, e5: w.e5, e10: w.e10,
    luts5: w.luts5, paths: w.paths_total ?? (w.paths ?? []).length, share: w.share_runs,
  }));
}

// ---- comparison page ----
export const groupsOf = (rows) => [...new Set(rows.map((r) => r.group || "(none)"))].sort();
export const sizesOf = (rows) => [...new Set(rows.map((r) => r.size_class).filter(Boolean))].sort();
export function filterRows(rows, groups, sizes) {
  return rows.filter((r) => (!groups || groups.has(r.group || "(none)")) && (!sizes || !sizes.size || !r.size_class || sizes.has(r.size_class)));
}
export function classCounts(rows) {
  const c = Object.fromEntries(CLASSES.map((k) => [k, 0]));
  for (const r of rows) if (r.klass in c) c[r.klass]++;
  return c;
}
// class counts per source: a row is one design from one source, so these count designs per source
export function classCountsBySource(rows) {
  const out = {};
  for (const r of rows) (out[r.source || "(none)"] ??= []).push(r);
  return Object.fromEntries(Object.entries(out).sort().map(([k, v]) => [k, { n: v.length, ...classCounts(v) }]));
}
export const designCount = (rows) => new Set(rows.map((r) => (r.group || "") + "/" + r.design)).size;
const ok = (v) => v !== null && v !== undefined && !Number.isNaN(v);

// one axis: linear from 0, or log10 of the positive values with the zeros on a marked floor one half decade
// below the smallest positive value (no "0" tick unless a zero is drawn); returns px(v), the ticks and hasZero
export function axisScale(vals, log, p0, p1) {
  const mx = Math.max(1e-9, ...vals);
  if (!log) return { px: (v) => p0 + (p1 - p0) * v / mx, ticks: [0, 0.5, 1].map((f) => mx * f), zero: false };
  const pos = vals.filter((v) => v > 0), zero = vals.some((v) => v <= 0);
  const lo = Math.log10(pos.length ? Math.min(...pos) : 1) - 0.15, hi = Math.max(Math.log10(pos.length ? Math.max(...pos) : 1) + 0.1, lo + 0.5);
  const floor = zero ? lo - 0.5 : lo;
  const px = (v) => p0 + (p1 - p0) * ((v > 0 ? Math.log10(v) : floor) - floor) / (hi - floor);
  const ticks = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000].filter((v) => Math.log10(v) >= lo && Math.log10(v) <= hi);
  return { px, ticks: zero ? [0, ...ticks] : ticks, zero };
}

// scatter of two row fields; log axes are log10 and draw a zero on the floor line (the axis label says so);
// one point per row with its name and source in the tooltip
export function scatterSvg(rows, xk, yk, opt = {}) {
  const w = opt.w ?? 420, h = opt.h ?? 300, L = 46, B = 34, T = 8, R = 10;
  const pts = rows.map((r, i) => ({ r, i })).filter(({ r }) => ok(r[xk]) && ok(r[yk]));
  const ax = axisScale(pts.map(({ r }) => r[xk]), opt.log, L, w - R), ay = axisScale(pts.map(({ r }) => r[yk]), opt.log, h - B, T);
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="${escW(opt.title ?? yk + " against " + xk)}">`;
  s += `<line x1="${L}" x2="${w - R}" y1="${h - B}" y2="${h - B}" stroke="#6d7f99"/><line x1="${L}" x2="${L}" y1="${T}" y2="${h - B}" stroke="#6d7f99"/>`;
  const lab = (v) => (Math.abs(v - Math.round(v)) < 1e-9 ? String(Math.round(v)) : v.toFixed(1));
  for (const v of ax.ticks) s += `<text x="${ax.px(v).toFixed(1)}" y="${h - B + 13}" font-size="10" fill="#8b96a3" text-anchor="middle">${lab(v)}</text>`;
  for (const v of ay.ticks) s += `<text x="${L - 4}" y="${(ay.px(v) + 3).toFixed(1)}" font-size="10" fill="#8b96a3" text-anchor="end">${lab(v)}</text>`;
  const zl = (z) => (z && opt.log ? " (log; 0 on the axis line)" : "");
  s += `<text x="${(L + w - R) / 2}" y="${h - 4}" font-size="11" fill="#d8dee6" text-anchor="middle">${escW((opt.xlabel ?? xk) + zl(ax.zero))}</text>`;
  s += `<text transform="translate(11 ${(T + h - B) / 2}) rotate(-90)" font-size="11" fill="#d8dee6" text-anchor="middle">${escW((opt.ylabel ?? yk) + zl(ay.zero))}</text>`;
  for (const { r, i } of pts) {
    s += `<circle data-i="${i}" cx="${ax.px(r[xk]).toFixed(1)}" cy="${ay.px(r[yk]).toFixed(1)}" r="5" fill="${CLASS_COL[r.klass] ?? "#8b96a3"}" fill-opacity="0.8" stroke="#14171c"><title>${escW(r.design)} (${escW(r.group || "")}, ${escW(r.source || "")}): ${escW(xk)} ${fmtW(r[xk])}, ${escW(yk)} ${fmtW(r[yk])}, class ${escW(r.klass ?? "n/a")}</title></circle>`;
  }
  return s + "</svg>";
}
