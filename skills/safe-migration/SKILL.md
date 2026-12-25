---
name: safe-migration
description: Checks database migrations and schema changes for table locks, data loss and broken rollbacks before they reach production, and rewrites risky steps into a safe rollout. Load this skill before answering whenever the user shares, asks about or is about to run a migration on PostgreSQL or MySQL/MariaDB, whether raw SQL or from Prisma, Rails, Django, Alembic, Flyway, Knex, TypeORM or Liquibase. Load it even when the change looks small, already follows best practice, or the answer seems obvious, because those are the migrations whose hazards get missed. It covers adding, dropping, renaming or retyping columns, indexes, constraints, NOT NULL and backfills, and questions like "can I ship this?", "will this lock the table?", "can we roll this back?" or "it failed halfway, what now?". Not for tuning slow queries, designing a schema from scratch with no migration to check, or moving data between database servers or cloud providers.
license: MIT
metadata:
  version: "0.1.0"
---

# Safe migration

Review a migration as the last person to see it before production. A migration that passes on an empty dev database can still block every query on a busy table, or destroy data that no down script can bring back.

This is a review: read files and the repo freely, but do not run the migration or connect to a database unless the user asks. Do not edit the migration files unless asked; put rewrites in the report.

## 1. Gather context

**Start with one shell command that shows where you are and prints the user's files, with each path exactly as the user typed it:**

```bash
pwd; ls -la; cat migrations/0042_example.up.sql migrations/0042_example.down.sql
```

The shell already runs in the user's project, so a path like `migrations/...` works as it is. Do not turn it into an absolute path yourself. The only folder you have been told about so far is this skill's own, and the user's files are not there. For tools that need an absolute path, join the user's path to the `pwd` output.

If a read is refused or a file is missing, compare the path you used with the `pwd` output:

- **The path is outside that folder:** you asked for the wrong file. Leave that path alone and run the command above with the path the user typed. This is not a way around the refusal: it opens the file the user asked you to review, in the project they gave you.
- **The path is inside that folder and still refused:** respect the refusal. Do not try another tool. Tell the user which file you could not open, and ask them to paste it or allow access.

A review of files you never opened is a guess. If you could not read the migration, say so first and give no verdict.

Find these before judging, because the same SQL can be harmless or an outage depending on them:

- **The migration, up and down.** If the user names no file, look for new or changed migrations in the git diff, then the usual folders (`migrations/`, `db/migrate/`, `prisma/migrations/`, `alembic/versions/`).
- **Engine and version.** Check `docker-compose`, ORM config, CI config, and SQL dialect. Behaviour differs a lot between versions.
- **The SQL that will actually run.** For ORM migrations, work out the generated SQL. ORMs hide locks, and some turn a rename into a drop plus an add.
- **Transaction handling.** Does the tool wrap the file in one transaction? In Postgres, locks are held until commit, so one slow statement extends every earlier lock.
- **Table size and traffic.** Look for hints in the repo. A table created in this same migration is empty and unused, so locks on it do not matter.
- **Code that uses the changed columns.** Search the repo for each dropped, renamed or retyped name, including raw SQL, views, and background jobs.

Do not stop to ask about anything missing. Assume the table is large and busy, state the assumption, and say which findings would change if it is wrong.

## 2. Check every statement

**Open the reference for the engine before judging any statement, every time, even if you know the engine well.** The rewrites have details that are easy to get wrong from memory, and a wrong rewrite causes the outage this review is meant to prevent:

- PostgreSQL: [references/postgres.md](references/postgres.md)
- MySQL / MariaDB: [references/mysql.md](references/mysql.md)

These two files sit next to this `SKILL.md`, in the base directory given when the skill loaded. Use that exact path; do not assume `~/.claude/skills`, because the skill may be installed elsewhere.

For another engine, apply the questions below, and say that engine-specific lock behaviour needs checking against its docs.

Go through the statements in order and ask three questions of each.

**Locks: who is blocked, and for how long?**
- What lock does it take, and does it block reads, writes, or both?
- Is the lock held briefly, or while the table is scanned, rewritten or indexed?
- Even an instant change has to wait for its lock. Behind one long-running query, it queues, and new queries queue behind it. A short lock timeout is the fix for this.
- Which other tables are locked, such as the parent of a foreign key?

**Data loss: could a value be gone or changed afterwards?**
- Obvious: `DROP TABLE`, `DROP COLUMN`, `TRUNCATE`, `DELETE` or `UPDATE` with a missing or wrong `WHERE`.
- Quiet: narrowing a type, lossy casts, changing charset or time zone handling, `ON DELETE CASCADE`, deduplicating before a unique index, overwriting a column in a backfill, a rename done as drop plus add.
- Does anything check the data first, or copy it somewhere?

**Rollback: if this goes wrong at 3am, what happens?**
- Is there a down migration? If you looked and found none, report that as its own finding (at least a Warning), not as something you could not check: nobody should be writing the rollback during an outage. Tools without down files, such as Prisma, still need a stated recovery plan.
- Does the down truly reverse the up? Recreating a dropped column brings back the column, not its data. Call that irreversible even when a down file exists.
- Judge each down statement for locks as carefully as the up, using the reference. The reverse of a change can be slower than the change, and it runs during an incident.
- Does the down lose data that existed before the up? Losing only what was written to a column or table the up created is normal for a rollback. Give it one line under Rollback; it is not a finding and does not change the verdict.
- If it fails halfway, what state is left? MySQL DDL commits statement by statement, and Postgres concurrent operations run outside a transaction.
- Can the previous app version run on the new schema? During a deploy, old and new code run together, and an app rollback puts old code on the new schema.

## 3. Rate the findings

Rate by consequence on this table, not by how alarming the keyword looks:

| Severity | Meaning |
|---|---|
| **Blocker** | Likely outage, or permanent loss of data that is not known to be disposable |
| **Warning** | Harmful under plausible conditions: a long lock wait, a partial failure, a missing or untested rollback |
| **Note** | Worth improving, safe to ship |

The verdict follows from them: any blocker is **Do not run**, any warning is **Safe with changes**, otherwise **Safe to run**.

False alarms cost trust, and a reviewer who flags everything gets ignored. A risk the migration already handles is not a finding. In particular, a brief lock behind a short lock timeout is as safe as this change gets: the worst case is a few seconds of queueing, a clean failure and a retry. A down script that drops what its own up created is normal: mention the lost rows under Rollback, not as a finding. Do not invent findings for a clean migration; saying it is safe, and why, is a useful result. When a claim depends on something you could not see, say so.

## 4. Propose the safe version

Give each blocker and warning a concrete fix with SQL, in the same format as the project's migrations. For breaking changes the pattern is expand and contract, spread over several deploys:

1. **Expand:** add the new structure in a form the old code can ignore. In the same migration, make the old column optional if it is, or might be, `NOT NULL` without a default. Skip that and every insert fails later, as soon as the app stops writing the old column.
2. **Dual write:** deploy code that writes both old and new, and still reads the old.
3. **Backfill:** only once every running instance writes both, copy existing rows in small committed batches, outside the schema migration, resumable if it stops. Backfill any earlier and rows written afterwards by the old code stay empty, so users see missing values after the switch.
4. **Switch:** verify the data, then deploy code that reads the new structure and still writes both, so this deploy can be rolled back.
5. **Remove from code:** deploy code that neither reads nor writes the old column, with it gone from the ORM model or schema file too. ORMs such as Prisma select every column in the model, so a column still listed there is still being read. If the ORM tool generates the drop at this point, hold that migration back.
6. **Drop:** in a later release, when every running instance has the code from step 5, drop the old column in its own migration, with a short lock timeout.

Steps 5 and 6 never share a release. To drop a column with no replacement, make it optional first, then do steps 5 and 6. The SQL is in the column recipes: below for PostgreSQL, and in the reference for MySQL.

**Give every transaction its own SQL block, labelled with where it runs**, such as "migration file 2" or "outside a transaction". People paste a block into one file, and most tools wrap a file in one transaction. In Postgres this decides whether the rewrite is safe:

- `ADD CONSTRAINT ... NOT VALID` and `VALIDATE CONSTRAINT` never share a block. Together, the first lock is held for the whole scan, and `lock_timeout` does not help: it limits the wait for a lock, not how long the lock is held.
- One fenced block per file. Comments such as `-- file 2` inside a shared block are not enough, because the block gets pasted whole. If two columns or tables need the same steps, write the SQL out for each.
- `CREATE INDEX CONCURRENTLY` gets a block of its own, outside a transaction, with `lock_timeout` and `statement_timeout` off. Do not apply a general "set a lock timeout on every step" rule to it.

**Write out the SQL of every rollout step in full**, with the real table and column names and its timeout line. A step described only in a sentence, such as "add the check, validate it, then set NOT NULL", loses the details that make it safe. The user cannot see this skill's files, so never send them to "the reference" or "the recipe": copy the SQL into the report.

Show where each deploy boundary falls, since merging the steps into one release brings the original risk back. Keep the fix proportional: a small, quiet table may only need a lock timeout.

If a step cannot be reversed, do not write a down script that pretends otherwise. Say it is irreversible, and what recovery relies on, such as a verified backup or a copy of the data.

### PostgreSQL recipes

Start from these and change the names. They hold the details that are easy to lose. For MySQL, use the recipes in its reference: the syntax and the locks differ.

In these recipes, `SET LOCAL` assumes the tool wraps the file in a transaction. If it does not, use `SET`, because `SET LOCAL` does nothing there.

**Index.** `CONCURRENTLY` cannot run inside a transaction block, so turn off the tool's wrapper: Rails `disable_ddl_transaction!`, Django `atomic = False` with `AddIndexConcurrently`, Alembic `autocommit_block()`, Flyway `executeInTransaction=false`, Knex `config = { transaction: false }`. For other tools, check their docs. Put it in its own migration.

A failed build leaves an INVALID index, which still slows writes. `IF NOT EXISTS` would then skip over it, so drop it before retrying:

```sql
SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;
SET lock_timeout = 0;
SET statement_timeout = 0;
-- only if the query above lists it:
DROP INDEX CONCURRENTLY idx_orders_user_id;
CREATE INDEX CONCURRENTLY idx_orders_user_id ON orders (user_id);
RESET lock_timeout;
RESET statement_timeout;
```

Both timeouts are off on purpose, for the drop as well as the build. These commands wait for older transactions, and `lock_timeout` counts that wait, so even `5s` can cancel the build and leave another INVALID index. Waiting is harmless, because they do not block reads or writes. Before starting, look for long-running transactions in `pg_stat_activity`.

It is not supported on a partitioned parent: build on each partition concurrently, then create the parent index.

**Foreign key or check.** Commit between the steps, otherwise the first lock is held during the scan.

```sql
SET LOCAL lock_timeout = '5s';
ALTER TABLE orders ADD CONSTRAINT orders_user_fk
  FOREIGN KEY (user_id) REFERENCES users (id) NOT VALID;
```

```sql
-- next migration file, after the first has committed
SET LOCAL lock_timeout = '5s';
ALTER TABLE orders VALIDATE CONSTRAINT orders_user_fk;
```

New writes are checked straight away, so fix the application first if it still writes bad rows. Postgres does not index the referencing column by itself; without an index, deletes on the parent scan the child.

**NOT NULL (PG 12+).** The validated check lets `SET NOT NULL` skip its scan. This takes three migration files, each committed before the next:

```sql
-- file 1
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ADD CONSTRAINT users_email_nn CHECK (email IS NOT NULL) NOT VALID;
```

```sql
-- file 2: sharing a transaction with file 1 would block reads and writes for the whole scan
SET LOCAL lock_timeout = '5s';
ALTER TABLE users VALIDATE CONSTRAINT users_email_nn;
```

```sql
-- file 3
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ALTER COLUMN email SET NOT NULL;
ALTER TABLE users DROP CONSTRAINT users_email_nn;
```

PG 18 also accepts `ADD CONSTRAINT ... NOT NULL email NOT VALID` directly.

**Drop a column.** Three releases, in this order. The first and last migrations are never in the same file or release: the column has to be optional before the app stops writing it, or every insert fails until the drop.

```sql
-- release 1, migration: before any code change
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ALTER COLUMN old_notes DROP NOT NULL;
```

Release 2 is code only: it neither reads nor writes `old_notes`, and the column is gone from the ORM model.

```sql
-- release 3, migration: only when every running instance has the release 2 code
SET LOCAL lock_timeout = '5s';
ALTER TABLE users DROP COLUMN old_notes;
```

`DROP NOT NULL` is metadata only, and does nothing if the column is already nullable, so include it when you cannot see the definition.

**Replace or rename a column.** Four releases, in this order.

```sql
-- release 1, migration: add the new column and make the old one optional
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ADD COLUMN display_name text;
ALTER TABLE users ALTER COLUMN full_name DROP NOT NULL;
```

Release 1 code writes both columns and still reads the old one. Wait until every running instance has it, because rows written by older code after the backfill would stay empty. Then backfill:

```sql
-- outside the migration tool; repeat until it updates 0 rows
UPDATE users SET display_name = full_name
WHERE id IN (
  SELECT id FROM users WHERE display_name IS NULL AND full_name IS NOT NULL
  ORDER BY id LIMIT 5000 FOR UPDATE SKIP LOCKED
);
```

```sql
-- must return 0 before release 2
SELECT count(*) FROM users WHERE display_name IS NULL AND full_name IS NOT NULL;
```

If the new column must be `NOT NULL`, enforce it now, in three files:

```sql
-- file 1
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ADD CONSTRAINT users_display_name_nn CHECK (display_name IS NOT NULL) NOT VALID;
```

```sql
-- file 2
SET LOCAL lock_timeout = '5s';
ALTER TABLE users VALIDATE CONSTRAINT users_display_name_nn;
```

```sql
-- file 3
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ALTER COLUMN display_name SET NOT NULL;
ALTER TABLE users DROP CONSTRAINT users_display_name_nn;
```

Release 2 code reads the new column and still writes both. Release 3 code neither reads nor writes `full_name`, and it is gone from the ORM model. Without the `DROP NOT NULL` in release 1, every insert would fail from here on.

```sql
-- release 4, migration: only when every running instance has the release 3 code
SET LOCAL lock_timeout = '5s';
ALTER TABLE users DROP COLUMN full_name;
```

## Report format

The reader is deciding whether to press the button, often in a hurry. Lead with what they need for that, and say each thing once.

```markdown
# Migration review: <file or name>

**Verdict: Do not run | Safe with changes | Safe to run**
<One or two sentences: the main reason.>

**Assumptions:** <only what you guessed or could not see, and which finding it would change>

## Findings

### 1. [Blocker] <what goes wrong, in plain words>
- **Where:** `<file:line>` `<statement>`
- **Impact:** <lock taken, what it blocks and for how long, or which data is lost>
- **Fix:** <what to do; SQL here or a pointer to the rollout>

## Safe rollout
<Ordered steps with SQL and deploy boundaries.>

## Rollback
<What cannot be undone, the state after a partial failure, and the down script if it is missing.>

## Before you run it
<At most three checks whose result could change the plan.>
```

Limits that keep it readable:

- **Impact and Fix:** two sentences each, plus SQL. Show each piece of SQL once; when there is a rollout, findings point to its step.
- **Rollback:** three lines at most, only for what is irreversible, broken or missing.
- **Notes:** one line each, and only if the user would act on it. Merge findings that share a cause and a fix.
- **Sections:** leave out any that add nothing. If one small SQL fix solves everything, put it in the finding and skip the rollout.
- **Total:** 250 to 450 words of prose. SQL does not count, so never shorten or summarise SQL to save space. Do not repeat the user's facts back or list statements that are fine.

Never drop a blocker, a warning or an irreversible step to meet a limit. Shorten the wording instead.

A migration with no blockers or warnings gets this shorter form instead, under 150 words in all:

```markdown
# Migration review: <file or name>

**Verdict: Safe to run**
<Why it is safe, with the reason for any statement that looks dangerous but is not.>

**Rollback:** <what the down loses, or that it is clean>
**Check first:** <only if one unseen fact could change the verdict; otherwise leave out>
```

A finding at the right level of detail:

```markdown
### 1. [Blocker] Logins stop while Postgres scans the whole users table
- **Where:** `0042_email_required.sql:3` `ALTER TABLE users ALTER COLUMN email SET NOT NULL;`
- **Impact:** Takes ACCESS EXCLUSIVE and holds it for a full scan, so reads and writes on `users` wait until it finishes. Fails if any email is NULL.
- **Fix:** Backfill the NULLs, add a `NOT VALID` check, validate it in a separate transaction, then set NOT NULL. SQL in step 2 of the rollout.
```

"This may cause locking issues" is too vague: it names no lock, no one who is blocked, and no fix.

Order findings by severity.

Before sending the report, check that:

- every statement was judged, and any risky one appears in a finding
- nothing is said twice, and every section earns its place
- the verdict matches the highest severity, and no finding is only about a down that drops what its own up created
- you opened the reference, and every lock claim and rewrite matches it for this engine and version; for PostgreSQL, compare each rollout step with its recipe above, line by line
- every `CONCURRENTLY` block includes the two `SET ... = 0` lines
- no SQL block mixes statements that need separate transactions
- every rollout step has its complete SQL, and the word "recipe" appears nowhere, because the user cannot see one
- every other step that locks an existing table sets a short lock timeout, including each `ALTER` in a multi-step rewrite
- if a column is dropped, the rollout shows the SQL that makes it optional in a release before the code stops writing it (or says why that is not needed), never in the same file as the drop, removes it from the code in an earlier release than the drop, and shows the drop itself with its lock timeout
- if a column is replaced, code that writes both columns is fully deployed before the backfill, and the backfill is checked before any code reads the new column
- if there is no down migration, that is a numbered finding, not only a line under Rollback
- every blocker and warning has a concrete fix, and the rollout does not reintroduce a problem you flagged
