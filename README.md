# text-to-print

Describe an object in plain words and get a 3D model you can print: a language model writes OpenSCAD, which is rendered in a sandbox and checked for printability (closed mesh, overhangs, wall thickness, fits the bed) before anything reaches a printer.

**Status:** day 2 of about 10. The [architecture](docs/ARCHITECTURE.md) is agreed. A pinned OpenSCAD can be downloaded and run on code in a sandbox with time, memory and size limits; no model or printability checks yet.

## Quick start

```bash
uv sync
make lint test
uv run t2p tools get   # the pinned OpenSCAD 2026.12.04, 71 MB, checked by SHA-256
```

## License

MIT
