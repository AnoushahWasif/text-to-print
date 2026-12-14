"use strict";

// Everything shown comes from the JSON block and is set with textContent: the description is
// someone's typing and the rest came from a model.
(function () {
  const data = JSON.parse(document.getElementById("data").textContent);
  const $ = (id) => document.getElementById(id);
  const el = (tag, text, cls) => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  const run = data.run;
  const best = run.rounds.find((r) => r.number === run.best_round) || run.rounds[0];

  document.title = `t2p: ${data.description}`;
  $("description").textContent = data.description;
  const verdict = $("verdict");
  if (run.passed) {
    verdict.textContent = `Passed every check (round ${run.best_round} of ${run.rounds.length})`;
    verdict.className = "passed";
  } else if (run.stl_sha256) {
    verdict.textContent = `Best effort from round ${run.best_round}: ${run.stopped}, not every check passed`;
    verdict.className = "failed";
  } else {
    verdict.textContent = `No part: ${run.stopped}`;
    verdict.className = "failed";
  }
  $("meta").textContent = `model ${run.model} · OpenSCAD ${run.openscad} · t2p ${run.t2p} · ${run.finished}`;

  for (const [view, src] of Object.entries(data.views)) {
    const f = el("figure");
    const img = el("img");
    img.src = src; // data: URIs made by t2p from OpenSCAD's PNGs
    img.alt = `${view} view`;
    f.append(img, el("figcaption", view));
    $("views").append(f);
  }

  const checks = $("checks").querySelector("tbody");
  for (const c of best.checks) {
    const tr = el("tr");
    tr.append(el("td", c.passed ? "pass" : "FAIL", c.passed ? "passed" : "failed"), el("td", c.name), el("td", c.detail));
    checks.append(tr);
  }
  const note = (body, text) => {
    const tr = el("tr");
    const td = el("td", text);
    td.colSpan = 3;
    tr.append(td);
    body.append(tr);
  };
  if (!best.checks.length) note(checks, "Nothing was rendered, so nothing was checked.");

  for (const r of run.rounds) {
    const li = el("li");
    const state = r.passed ? "passed" : r.refused ? "code refused" : r.rendered ? "rendered" : "not rendered";
    li.append(el("strong", `Round ${r.number}: ${state}`), document.createTextNode(` (${r.seconds} s)`));
    if (r.problems.length) {
      const ul = el("ul");
      for (const p of r.problems) ul.append(el("li", p));
      li.append(ul);
    }
    $("rounds").append(li);
  }

  const params = $("parameters").querySelector("tbody");
  for (const [k, v] of Object.entries(best.parameters || {})) {
    const tr = el("tr");
    tr.append(el("td", k), el("td", String(v)));
    params.append(tr);
  }
  if (!Object.keys(best.parameters || {}).length) note(params, "none");

  $("code").textContent = data.code || "(no code)";
})();
