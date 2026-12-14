# text-to-print

Describe an object in plain words and get a 3D model you can print: a language model writes OpenSCAD, which is rendered in a sandbox and checked for printability (closed mesh, overhangs, wall thickness, fits the bed) before anything reaches a printer.

**Status:** day 1, architecture proposed in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Nothing to run yet.

## Quick start

```bash
uv sync
make lint test
```

## License

MIT
