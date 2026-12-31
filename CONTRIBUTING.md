# Contributing to walkscape

Bug reports, suggestions and code are welcome.

## Reporting a bug

Open an [issue](https://github.com/g-filomena/walkscape/issues), best of all with the `id` of the
OpenStreetMap way that went wrong, the place, and the version
(`python -c "import walkscape; print(walkscape.__version__)"`).

## Setting up a development environment

```bash
git clone https://github.com/g-filomena/walkscape.git
cd walkscape
pip install -e ".[streets,test,docs,dev]"
```

## Checks to run before opening a pull request

```bash
ruff check walkscape tests
ruff format --check walkscape tests
pytest
sphinx-build -W -b html docs docs/_build/html
```

The same checks run in CI, the tests on Python 3.10 to 3.13.

## Rules

- A rule must work for any city: no name, distance or tag of one place in the code. A threshold is
  a physical statement in metres, or is read from the city's own data.
- A road or a walkway leaves the network by a named rule, and the report says which.
- Every new rule comes with a test on a small synthetic geometry, and with its line in the
  [manual](docs/osm_manual.md).

## Pull requests

- Keep a pull request to one change, and describe what it changes and why.
- Add a line to `CHANGELOG.md` under `## [Unreleased]` for user-visible changes.

Contributions are under GPL-3.0-or-later, as the rest of the code.
