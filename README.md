<img src="assets/icon.svg" alt="" width="96" height="96">

# safe-migration

An agent skill that reviews database migrations before they reach production. It checks every statement for table locks, data loss and broken rollbacks, then rewrites the risky steps into a safe rollout.

A migration that passes on an empty dev database can still block every query on a busy table, or destroy data that no down script can bring back.

## What you get

Ask in plain words:

```text
Can you check this migration before I run it on prod tonight?
Will this ALTER TABLE lock the orders table?
Can we roll this back?
```

The review starts with a verdict: **Do not run**, **Safe with changes** or **Safe to run**. Each finding names the statement, the lock or lost data, and a fix with SQL:

```markdown
### 1. [Blocker] Logins stop while Postgres scans the whole users table
- **Where:** `0042_email_required.sql:3` `ALTER TABLE users ALTER COLUMN email SET NOT NULL;`
- **Impact:** Takes ACCESS EXCLUSIVE and holds it for a full scan, so reads and writes on `users` wait until it finishes. Fails if any email is NULL.
- **Fix:** Backfill the NULLs, add a `NOT VALID` check, validate it in a separate transaction, then set NOT NULL. SQL in step 2 of the rollout.
```

It is review-only. It does not run migrations, connect to a database or edit your migration files unless you ask.

## Install

Choose one method per agent.

| Where you use your agent | Install |
|---|---|
| Claude Code | The two commands below |
| Codex, Cursor, Copilot and other [Agent Skills](https://agentskills.io) hosts | `npx skills add PoserDungeon2003/safe-migration -g` |
| claude.ai | Open [safe-migration in the Claude plugin directory](https://claude.ai/customize/plugins/id/789c13d2-d000-489d-8d0b-8c15b7355f96%40anthropic-plugin-directory) and add it. Or download `safe-migration.skill` from [Releases](https://github.com/PoserDungeon2003/safe-migration/releases) and upload it as a custom skill |

In a Claude Code session:

```text
/plugin marketplace add PoserDungeon2003/safe-migration
/plugin install safe-migration@safe-migration
```

The skill starts on its own when you write, review or are about to run a migration. In Claude Code you can also call it with `/safe-migration:safe-migration`.

## What it covers

| | |
|---|---|
| **Engines** | PostgreSQL (checked against the 18 docs) and MySQL (checked against the 8.4 docs). MariaDB and Aurora can differ, so check their docs too |
| **Migration tools** | Plain SQL, Prisma, Rails, Django, Alembic, Flyway, Knex, TypeORM, Liquibase |
| **Not for** | Tuning slow queries, designing a schema from scratch, or moving data between servers |

For the best review, say which engine version you run, how big the table is, and whether your tool wraps each file in a transaction. If you leave these out, the skill assumes a large, busy table and says so.

## Development

[AGENTS.md](AGENTS.md) describes the layout and the packaging rules.

```bash
python3 -m pytest -q                         # packaging checks
claude --plugin-dir plugins/safe-migration   # try the working tree in Claude Code
```

## License

[MIT](LICENSE)
