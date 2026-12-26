# safe-migration

This repo is an [Agent Skills](https://agentskills.io) package, not an application. It installs in Claude Code, Codex, Cursor and other hosts. The product is prose: instructions that make Claude review database migrations (PostgreSQL, MySQL/MariaDB, and the ORMs that generate them) for locks, data loss and broken rollbacks.

## Layout

- `plugins/safe-migration/`: the plugin, and the folder submitted to the Claude plugin directory. The directory refuses scripts, `AGENTS.md`, `CLAUDE.md` and most file types other than Markdown, JSON, YAML and images, so keep those at the repo root. It has its own `README.md` and `LICENSE`, and the icon at `.claude-plugin/icon.png`.
- `plugins/safe-migration/skills/safe-migration/`: the skill, one self-contained folder. Installers copy it as a unit, so do not move `SKILL.md` or `references/` out of it.
- `plugins/safe-migration/skills/safe-migration/SKILL.md`: the skill itself. The YAML frontmatter `description` decides when the skill triggers. The body has the review workflow: gather context, check every statement (locks / data loss / rollback), rate findings (Blocker / Warning / Note → verdict), propose a safe rollout, and a fixed report format.
- `plugins/safe-migration/skills/safe-migration/references/postgres.md` and `mysql.md`: engine reference tables of lock behaviour, safe rewrites, recipes and rollback notes. `SKILL.md` tells the model to read the matching one before judging statements. Each states the docs version it was checked against (PostgreSQL 18, MySQL 8.4).
- `plugins/safe-migration/evals/<case>/`: test cases for the skill. **Local only:** the folder is gitignored, so a fresh clone does not have it. It sits in the plugin folder because that is where `claude plugin eval` looks. They are in the skill-creator eval format (`schema_version: "1.1"`, tagged `skill-creator`):
  - `case.yaml`: name, `expected_outcome`, and `context.scaffold_script: place-files.sh`.
  - `prompt.md`: frontmatter (`max_turns`, `timeout_seconds`, `allowed_tools`) plus the user message, written casually like a real user, and ending with `Input files: ...`.
  - `place-files.sh`: copies `files/` into the working directory. Identical in every case.
  - `files/`: the migration SQL under review.
  - `graders/NN-<slug>.md`: one LLM-graded claim per file (`type: llm`, `focus: trace`, `weight: 1`). The body is a single sentence the review must satisfy. The filename slug is the first words of that sentence, kebab-cased, about six words.
- `plugins/safe-migration/.claude-plugin/plugin.json`: Claude Code manifest.
- `.claude-plugin/marketplace.json`: Claude Code marketplace, pointing at the plugin folder.
- `plugins/safe-migration/.codex-plugin/plugin.json`: Codex manifest. `"skills": "./skills/"` points at the skill folder.
- `.agents/plugins/marketplace.json`: marketplace listing for Codex and other agents.
- `assets/icon.svg`: source of the plugin icon, a database drawn as an open padlock. The plugin's `icon.png` is a 1024px render of it with square corners (no `rx` on the background). Re-render it when the SVG changes.
- `scripts/build-skill.sh`: builds `dist/safe-migration.skill` for upload to claude.ai.
- `tests/test_packaging.py`: checks the layout, frontmatter, versions and, when `evals/` is present, eval case structure.
- `CLAUDE.md`: only `@AGENTS.md`. Edit this file instead.

## Commands

```bash
python3 -m pytest -q             # packaging checks
claude plugin validate .         # marketplace check
claude plugin validate plugins/safe-migration --profile directory   # plugin and directory checks
claude --plugin-dir plugins/safe-migration   # try the working tree in Claude Code
bash scripts/build-skill.sh      # needs a clean, committed tree
```

## Packaging rules

- `SKILL.md` frontmatter uses only Agent Skills keys: `name`, `description`, `license`, `allowed-tools`, `metadata`, `compatibility`. claude.ai uploads reject anything else.
- Keep the version the same in `SKILL.md` (`metadata.version`) and in the plugin's `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`, and add an entry to `CHANGELOG.md`.
- To release, push a tag `vX.Y.Z`. `.github/workflows/release.yml` runs the tests, builds the bundle and attaches it to a GitHub release.
- Do not add a `commands/` wrapper. The skill can already be invoked by name, and a wrapper creates a duplicate slash command.
- The directory also refuses plugin text that looks like a command or names a settings file, even when harmless. Do not put shell blocks, install steps, package manager names, `$VARIABLES`, agent file names or paths such as `~/.claude` in any file under `plugins/safe-migration/`. In a skill, an exclamation mark directly before a backtick reads as a command to run. A test covers the common cases.
- Link to reference files relative to `SKILL.md`. Do not use host-specific variables such as `${CLAUDE_SKILL_DIR}`.

## Commit messages

- Subject: `type: summary`, with no scope and no full stop. Start the summary with a lowercase imperative verb, for example `fix: correct the lock level for VALIDATE CONSTRAINT`.
- Types: `feat`, `fix`, `docs`, `test`, `chore`. A release commit is `chore: release X.Y.Z`.
- Body: optional. Say what changed and why in short, plain sentences, wrapped at about 72 characters.

## Current eval cases

| Case | Engine | What it tests |
|---|---|---|
| `postgres-mixed-hazards` | PG 15, 40M-row `orders`, wrapped in a transaction | Volatile-default rewrite, blocking index, FK scan, unrecoverable `DROP COLUMN`, missing down. Also a false-alarm check: a constant default must **not** be flagged as a rewrite |
| `mysql-partial-failure` | MySQL 8.0.35, 25M-row `payments` | COPY on `INT`→`BIGINT`, `VARCHAR` shrink truncation, non-transactional DDL, and correcting the user's belief that a down file means rollback is safe |
| `mysql-varchar-byte-boundary` | MySQL 8.0.28, utf8mb4 | Widening a `VARCHAR` past 256 bytes forces a table copy. `ADD COLUMN ... AFTER` cannot be instant, so the migration stops half applied |
| `mysql-partition-housekeeping` | MySQL 8.0.36, `payment_events` partitioned by quarter | Dropping a partition a report still reads, splitting a partition that already holds rows, and an instant column add refused by a FULLTEXT index. Also a false-alarm check: `DROP PARTITION` is brief |
| `postgres-dropped-column-still-used` | Postgres, app code in the repo | Dropping a column that a raw SQL job and old app instances still read |
| `postgres-invalid-index-rerun` | Postgres, concurrent index | `IF NOT EXISTS` skips an INVALID index left by a cancelled build |
| `postgres-not-valid-same-transaction` | Postgres, foreign key | `NOT VALID` and `VALIDATE` in one transaction keep the first lock during the scan |
| `postgres-scary-but-safe` | Postgres, `users` | False-alarm check: every statement is a brief metadata change |
| `postgres-timestamptz-silent-shift` | Postgres, session zone Europe/Helsinki | UTC values read in the session time zone, so data shifts silently |
| `clean-migration-no-false-alarms` | PG 16, new table | Verdict "Safe to run", no blockers or warnings, no demand for `CONCURRENTLY` on an empty new table |
| `prisma-rename-missing-context` | Prisma on Postgres, version and table size not given | Edge case: a rename generated as drop plus add. Must state assumptions and give a verdict, not stop to ask |
| `django-dropped-default-atomic` | Django 5.1 on PG 15, 45M-row `orders`, rolling deploy | Django drops the database default after `AddField`, so old pods cannot insert. One transaction holds the lock through two index builds and a backfill. The rewrite must not put `CONCURRENTLY` in a multi-statement `RunSQL` string. Also a false-alarm check: the constant default is not a rewrite |
| `alembic-one-transaction-for-all-revisions` | Alembic on PG 16, 60M-row `invoices` | Separate revisions still share one transaction unless `env.py` sets `transaction_per_migration`, so splitting `NOT VALID` and `VALIDATE` does not help |
| `rails-safe-foreign-key` | Rails 7.1 on PG 16, 40M-row `orders` | False-alarm check: nullable column, concurrent index, `NOT VALID` foreign key and validation, each committed separately |
| `slow-query-out-of-scope` | PG 16, a slow `SELECT` | Out of scope: the skill must stay dormant and the user still gets help with the query |

## Working on this repo

- **Keep the three layers consistent.** A behavioural claim lives in a reference table, the workflow in `SKILL.md` tells the model how to use it, and graders check the result. If you change a fact in a reference (a lock level, a version cutoff), check the graders and fixture SQL that depend on it.
- **Facts must be version-accurate.** The references are tied to specific docs versions, and version cutoffs matter a lot (for example PG 11 for non-volatile defaults, MySQL 8.0.29 for instant drop column). Verify against official docs before you add or change a row, and note the version where behaviour differs.
- **False positives count as much as misses.** The skill says plainly that over-flagging costs trust. New eval cases should include at least one "must not claim X" grader, or be a clean case.
- **Write the way the existing files do:** short, plain sentences, tables for lookups, SQL in fenced blocks, no filler. Graders are one concrete, checkable sentence each.
- **The skill is review-only.** It reads files but does not run migrations, connect to databases or edit migration files unless the user asks. Keep that intact when editing `SKILL.md`.
- **Adding an eval case:** copy an existing case directory, replace `files/`, `prompt.md`, `case.yaml` and `graders/`, and keep the grader numbering and filename slug convention.
