# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Togura (「極めてシンプルな機関リポジトリ」) is a Python CLI built with [Typer](https://typer.tiangolo.com/). It manages repository records as YAML files (JPCOAR 2.0 metadata) and generates a static site, JPCOAR/JaLC XML, RO-Crate and ResourceSync output from them. Source lives under `src/togura/` (src layout). Code comments and user-facing messages are in Japanese.

## Setup

```bash
uv sync
```

The project uses `uv` (`uv.lock`, `.python-version`). `ruff`, `ty` and `types-lxml` are in the `dev` dependency group, which `uv sync` installs by default.

## Commands

| Task | Command |
|------|---------|
| Run CLI | `uv run togura` |
| Run tests | `uv run pytest` |
| Run single test | `uv run pytest tests/test_migrate.py::test_whole_document_matches_sample` |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format .` |
| Type check (also run in CI) | `uv run ty check src tests/*.py` |

## Code navigation

Prefer the LSP tool (`ty` server, from the `astral` plugin) over grep for Python symbols: definitions, references, types and call hierarchies. Use grep for plain text, YAML keys and non-Python files, or if LSP is unavailable.

## Architecture

- `src/togura/cli.py` — CLI entry point (`togura = "togura.cli:app"`) and the implementation of its commands: `setup`, `generate`, `publish` (uploads `public/` by running the external `rclone`), `migrate`, `update-embargo`, `validate`, and the `work-file` sub-app. `check-expired-embargo` is a hidden, deprecated alias for `update-embargo`.
- `src/togura/migrate.py` — harvests JPCOAR XML over OAI-PMH (`oaipmh_scythe.Scythe`) and writes one `jpcoar20.yaml` per record. Inverse of `jpcoar.py`.
- `src/togura/jpcoar.py` — converts `jpcoar20.yaml` to JPCOAR 2.0 XML.
- `src/togura/jalc.py`, `ro_crate.py`, `resourcesync.py`, `html.py` — other output formats; `templates/` holds the HTML templates.
- `src/togura/schema/jpcoar.yaml` / `jpcoar.json` — JSON Schema for `jpcoar20.yaml`. Keep the two files in sync.
- `src/togura/samples/<NN_name>/jpcoar20.yaml` — sample records copied into new projects by `togura setup` (which also creates the folders and `config.yaml`, and is idempotent), and used as fixtures by several tests.

## YAML key conventions

The YAML keys must agree across `schema/jpcoar.json`, `jpcoar.py` (reader) and `migrate.py` (writer). When they disagree, `jpcoar.py` and the schema are the reference. Examples: `jpcoar_publisher[].publication_place`, `conference[].conference_date.start_day` (integers), `conference[].conference_country.conference_country`, `holding_agent.holding_agent_name_identifier.identifier`, `dataset_series` (boolean), `creator_name[].name_type` / `contributor_name[].name_type` (`nameType`), `file[].uri` is optional (a `jpcoar:file` may have only an extent), name identifiers use the `nameIdentifierURI` as `identifier` when present, except `degree_grantor[].name_identifier[]`, which keeps the element text in `identifier` and the URI in the optional `name_identifier_uri`.

## Tests

- `tests/test_migrate.py` — round-trip test: each `tests/jpcoar/schema/2.0/samples/<NN_name>.xml` (JPCOAR 2.0 sample XML) is fed through `migrate.migrate()` with `Scythe` mocked, and the output must equal `src/togura/samples/<NN_name>/jpcoar20.yaml`. Cases are discovered automatically from XML files that have a matching sample directory.
- Treat the XML files in `tests/jpcoar/schema/2.0/samples/` as the source of truth: if migration output and a sample YAML disagree, fix `migrate.py` or the sample YAML, never the XML.
- `tests/test_jpcoar.py`, `test_jalc.py`, `test_html*.py` read the sample YAMLs too, so editing a sample can surface bugs in other converters.
