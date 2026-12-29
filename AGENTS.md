# AGENTS.md

## Project

Aleph is a Python CLI for capturing Google Street View photos, satellite imagery, and OSM data for AI agents. It requires no browser or API key.

- `alephgeo/__main__.py`: command-line entry point
- `alephgeo/`: capture, networking, geometry, Street View, and terrain code
- `tests/`: unit tests
- `README.md`: setup, usage, and troubleshooting.
- `resources/`: assets and resources

## Changes

- Keep the CLI minimal and simple
- Completely ignore backward compatibility
- Do not add tests unless they really matter to avoid future regressions
- Run the offline tests with `python -m unittest discover -v`

## Git workflow

- Develop on `develop`. Keep it local, without a remote tracking branch. Never publish it.
- Only `main` goes to GitHub. Do not use `git push --all` or `git push --mirror`.
- Commit, integrate into local `main` and push only when explicitly requested. A local merge does not authorize a push.
- To publish an approved release, use `git push origin main`. Preserve uncommitted work and local files.
- `origin` is colarelli/Aleph. Keep Belluxx/Aleph as `upstream` for fetching only.
