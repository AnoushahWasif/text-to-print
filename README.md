# text-to-print

[![CI](https://github.com/AnoushahWasif/text-to-print/actions/workflows/ci.yml/badge.svg)](https://github.com/AnoushahWasif/text-to-print/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Describe an object in plain words and get an STL for a 3D printer. A language model running on your own machine writes OpenSCAD, which `t2p` checks, renders in a sandbox, and tests for printability: is the mesh closed, is it one part, does it sit flat on the bed, does it fit the printer, are there overhangs that need supports, are the walls thick enough. Problems go back to the model for another try. The result is a part, a report, and honest numbers on how often this works. Right now: not often enough.

![A real report: it passed every check, and it has no letters](docs/img/report-sign.png)

*A real run on the test set: "a raised name sign 120 x 40 mm with the letters T2P on it". It passed all seven checks, and it's a blank plate with no letters. The checks know whether a part can be printed, not whether it's the part you asked for.*

## What it does

- **`t2p make "a desk tray 120 x 80 mm…" -o out/`**: ask the model, check its code, render it, run seven printability checks, and send any problems back for up to 3 fix rounds. It writes `part.stl`, `part.scad`, `run.json` and a `report.html` with four previews, every check, each round and the code.
- **`t2p check model.stl`**: the seven checks on any STL.
- **`t2p tweak out/ --set width=90`**: change a part's sizes and re-check it without asking the model again.
- **`t2p tools get`**: download the pinned OpenSCAD once, checked by SHA-256.

## How it works

```mermaid
flowchart LR
    D[description] --> P[prompt]
    P --> M[local model<br/>Ollama]
    M --> C[code check<br/>no file access, caps]
    C -->|refused| F[fix round]
    C --> R[OpenSCAD in a sandbox<br/>STL + previews]
    R --> K[7 mesh checks]
    K -->|problems| F
    F --> M
    K --> O[part + report<br/>a person decides]
```

The model's OpenSCAD is treated as hostile code. OpenSCAD can read files on the machine (`import`, `surface`, `include`, `use`), so the code is checked by a tokeniser that reads it the way OpenSCAD's own lexer does, and then run in an empty folder with time, memory and output-size limits. Each layer is tested on its own: an absolute-path `import` of a planted file *does* get through the sandbox alone, and the check refuses it. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has the components, the decisions with their measurements, and a STRIDE threat model.

## Quick start

Python 3.12, [uv](https://docs.astral.sh/uv/), and [Ollama](https://ollama.com) for `make`.

```bash
uv sync
make lint test
uv run t2p tools get                 # OpenSCAD 2026.12.04, 71 MB, checked by SHA-256
ollama pull qwen2.5-coder:7b         # 4.7 GB
uv run t2p make "an open box 40 x 30 x 15 mm with 2 mm walls" -o out/box
uv run t2p tweak out/box --set width=60
```

Printer defaults are a 220 × 220 × 250 mm bed, 0.4 mm nozzle, 0.8 mm minimum wall and 45° overhangs; `t2p check` takes `--bed`.

## Results

Thirty descriptions were written and committed **before any model was run**: 12 for choosing things (dev) and 18 held back and scored once (test). Everything ran on this laptop's CPU (Intel, 12 logical cores, 16 GB RAM) with temperature 0.

**Choosing the model** (`bench/models.py`, `reports/models-dev.json`, dev set):

| | qwen2.5-coder:3b | qwen2.5-coder:7b |
|---|---|---|
| Passed every check | 4 of 12 | **6 of 12** |
| …only after a fix round | 0 | 1 |
| Median time per part | **84 s** | 204 s |

**The test set, scored once** (`reports/models-test.json`, qwen2.5-coder:7b):

| | |
|---|---|
| Answered in the right shape | 18 of 18 |
| Rendered | 17 of 18 |
| **Passed every check** | **7 of 18 (39%)**, all on the first answer |
| Rescued by the fix loop | 0 of 11 |
| Checks failed by the rest | one body 9, overhangs 6, fits 2, walls 1 |
| Median time per part | 144 s |
| Looks like what was asked | not judged by a person |

What the numbers say:
- **The fix loop doesn't earn its time with these models.** Across all 30 descriptions it turned a failure into a pass once. The 3b model sent back byte-identical code after being told exactly what was wrong.
- **Better feedback helps a little, not enough to show in the total.** After the test run, three changes were made and measured on the dev set only (`reports/models-dev-feedback.json`): a separate part is now described by size, place and gap; a common syntax error (a shape stored in a variable, `box = difference() {...};`, 3 of the 7b model's 6 dev failures) comes back with its fix; and a round that renders at last counts as progress. The open box was then rescued in both re-runs, and a second part went from unparseable to rendering. The total stayed at 6 of 12, because a different part's first answer changed: even at temperature 0, 3 of 12 first answers weren't byte-identical between runs, so a difference of one part is noise at this size. A fourth change then named the modules and variables OpenSCAD ignored (`box()` that doesn't exist, `pi` for `PI`), which until then left only "top level object is empty". In its re-run (`reports/models-dev-names.json`, 7 of 12, one of them a varied first answer) the pen holder rendered for the first time in any run, as two 1 mm cubes, and the model then resent the same code.
- **Passing isn't the same as right.** The business card holder that "holds cards upright" came out as a flat strip, and the name sign above has no letters; both passed. Faithfulness can be judged by hand on the page `bench/sheet.py` builds (one row per part, yes / partly / no), but nobody has marked it, so there's no faithfulness number.
- **What the checks catch most** is a part sealed on top over a hollow (a box or cup that isn't open), which can't print. At first the check called it "a floating part", which sent the model the wrong way; it now names a sealed hollow.

**The checks themselves** were tested on hand-made parts with one known fault each:

| Part | Result |
|---|---|
| a box missing one triangle | not closed (3 open edges) |
| an inside-out box | caught |
| a cube floating above a block | two bodies |
| a sphere | under 1 mm² on the bed |
| a 0.5 mm plate, a tray with 0.5 mm walls | thin walls (95% and 56% of the surface) |
| a 60° slope, a mushroom cap | overhang (800 and 656 mm²) |
| a 40° slope, a 2 mm tray, a solid block | pass |

**OpenSCAD itself**: the 2026.12.04 development snapshot's Manifold backend rendered a test part in 0.29 s, against 31.3 s for the 2021.01 stable release, which is why a snapshot is pinned.

## Security

- **Model-written code:** refused before it runs if it uses `import`, `surface`, `include`/`use`, the DXF functions or a font file, or sets `$fn`, `$fs`, `$fa` or a literal range past its caps. Then OpenSCAD runs as a child process with an argument list, in an empty temporary folder, with no library path and limits of 60 s, 2 GB and a 200 MB STL; the whole process tree is killed at a limit.
- **Parameters for `tweak`:** OpenSCAD evaluates `-D name=value` as code, so only the run's own parameter names are accepted and values are formatted by Python as plain numbers or `true`/`false`, checked again where they become arguments.
- **The model client:** talks only to a loopback address (even from `OLLAMA_HOST`), ignores proxy settings, refuses redirects, and caps the answer at 3,000 tokens.
- **The report page:** everything from the model and the description is embedded as escaped JSON and shown with `textContent`, under a hash-pinned Content-Security-Policy that allows images only from `data:`.
- **Downloads:** OpenSCAD is pinned by URL, size and SHA-256 (its PGP signature was checked against OpenSCAD's published key when pinned), and unpacked without letting any entry land outside its folder.

Each has tests. For the code check, the library path, the `-D` name check and the model client's three network rules, the protection was also removed on purpose to confirm a test then fails.

## Project structure

```
src/t2p/
  tools.py      pinned portable OpenSCAD
  scadcheck.py  the code check
  render.py     sandboxed render to STL or PNG, -D overrides
  checks.py     the seven printability checks
  prompt.py     what the model is asked
  answer.py     the model's answer, parsed strictly
  llm.py        Ollama client, loopback only
  hints.py      plain explanations for common OpenSCAD mistakes
  loop.py       ask, check, render, check the mesh, fix; run.json
  report.py     report.html   (report/: page.html, page.css, report.js)
  tweak.py      new parameter values without the model
  cli.py        the t2p command
tests/          256 tests; CI runs them on Linux with the real OpenSCAD
bench/          model comparison and the faithfulness sheet
eval/           the 30 descriptions, written before any model ran
reports/        dev and test results
```

## Stack

Python 3.12 with uv; OpenSCAD 2026.12.04 (Manifold backend, run as a separate program); trimesh, NumPy, SciPy, networkx and rtree for the mesh checks; psutil for the sandbox limits; Ollama 0.40.22 with qwen2.5-coder; plain HTML, CSS and JavaScript for the report. pytest, ruff, and GitHub Actions running tests, pip-audit and Gitleaks.

## Limitations

- **It mostly doesn't work yet.** 39% of test parts pass every check, and some of those aren't the part that was asked for. Faithfulness wasn't judged by a person.
- **The fix loop barely helps** with these local models (one rescue in 30). A larger model might use the feedback, but that's untested. A paid model wasn't tried (it needs a separate decision). qwen2.5-coder:14b was tried on the dev set and stopped after 4 of 12 parts when the laptop ran out of memory (it needs about 11 GB free). It passed 0 of those 4, against 2 of 4 for the 7b, and took 4 to 12 minutes per part against 1 to 4. Four parts is too few to call it worse.
- **Checks are geometric only.** Nothing here knows about strength, material, tolerances between parts that fit together, or how much load a part can take. Don't use it for anything load-bearing.
- **Known false alarm:** the top of a small horizontal hole counts as overhang, though printers usually bridge it.
- **Parts aren't re-oriented.** A part that would print well on its side is checked as modelled.
- **Slow on a CPU:** a median 144 s per part with the 7b model, plus about 1 s per preview.
- **Only Windows and Linux** have a pinned OpenSCAD.

## License

MIT. OpenSCAD is GPL-2.0 and is downloaded and run as a separate program, not shipped.
