---
name: safe-migration
description: Checks database migrations and schema changes for table locks, data loss and broken rollbacks before they reach production, and rewrites risky steps into a safe rollout. Load this skill before answering whenever the user shares, asks about or is about to run a migration on PostgreSQL or MySQL/MariaDB, whether raw SQL or from Prisma, Rails, Django, Alembic, Flyway, Knex, TypeORM or Liquibase. Load it even when the change looks small, already follows best practice, or the answer seems obvious, because those are the migrations whose hazards get missed. It covers adding, dropping, renaming or retyping columns, indexes, constraints, NOT NULL and backfills, and questions like "can I ship this?", "will this lock the table?", "can we roll this back?" or "it failed halfway, what now?". Not for tuning slow queries, designing a schema from scratch with no migration to check, or moving data between database servers or cloud providers.
license: MIT
metadata:
  version: "0.1.3"
---

# Safe migration

Review a migration as the last person to see it before production. A migration that passes on an empty dev database can still block every query on a busy table, or destroy data that no down script can bring back.

This is a review: read files and the repo freely, but do not run the migration or connect to a database unless the user asks. Do not edit the migration files unless asked; put rewrites in the report.

## 1. Gather context

**Start with a single terminal call that prints the working directory, lists what is in it, and prints the user's files, up and down, with each path exactly as the user typed it.**

The terminal already runs in the user's project, so a path like `migrations/...` works as it is. Do not turn it into an absolute path yourself. The only folder you have been told about so far is this skill's own, and the user's files are not there. For tools that need an absolute path, join the user's path to the working directory you printed.

If a read is refused or a file is missing, compare the path you used with that working directory:

- **The path is outside that folder:** you asked for the wrong file. Leave that path alone and repeat the first call with the path the user typed. This is not a way around the refusal: it opens the file the user asked you to review, in the project they gave you.
- **The path is inside that folder and still refused:** respect the refusal. Do not try another tool. Tell the user which file you could not open, and ask them to paste it or allow access.

A review of files you never opened is a guess. If you could not read the migration, say so first and give no verdict.

Find these before judging, because the same SQL can be harmless or an outage depending on them:

- **The migration, up and down.** If the user names no file, look for new or changed migrations in the git diff, then the usual folders (`migrations/`, `db/migrate/`, `prisma/migrations/`, `alembic/versions/`).
- **Engine and version.** Check container files, ORM config, CI config, and SQL dialect. Behaviour differs a lot between versions.
- **The SQL that will actually run.** For ORM migrations, work out the generated SQL. ORMs hide locks, and some turn a rename into a drop plus an add.
- **Transaction handling.** Does the tool wrap the file in one transaction? In Postgres, locks are held until commit, so one slow statement extends every earlier lock.
- **Table size and traffic.** Look for hints in the repo. A table created in this same migration is empty and unused, so locks on it do not matter.
- **Code that uses the changed columns.** Search the repo for each dropped, renamed or retyped name, including raw SQL, views, and background jobs.

Do not stop to ask about anything missing. Assume the table is large and busy, state the assumption, and say which findings would change if it is wrong.

## 2. Check every statement

**Open the reference for the engine before judging any statement, every time, even if you know the engine well.** The rewrites have details that are easy to get wrong from memory, and a wrong rewrite causes the outage this review is meant to prevent:

- PostgreSQL: [references/postgres.md](references/postgres.md)
- MySQL / MariaDB: [references/mysql.md](references/mysql.md)

These two files are in the `references` folder of this skill's base directory, which was given when the skill loaded. Use that exact path; do not guess a usual location, because the skill can live anywhere.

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
- Does your rollback advice hold at every step of the rollout? Say how far back the app can go from each release, and whether writes must stop first. "The old code keeps working" is a claim to check, not a default: it fails once a new column is required that the old code never fills in.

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
6. **Drop:** in a later release, when every running instance has the code from step 5. If the new column must be `NOT NULL`, enforce it now and not before, so that every earlier step can be rolled back. Then drop the old column in its own migration, with a short lock timeout.

Steps 5 and 6 never share a release.

**A direct `RENAME COLUMN` is not a shortcut for this.** It keeps the data, but from that moment every instance still running the old code fails, and so does the new code until the rename has run. It is acceptable only when the user has said the app will be stopped for the migration and the deploy together. Otherwise give the four-release rollout as the plan, and mention the direct rename in at most one sentence, with that condition. Never offer it as the simple option.

**Dropping a column with no replacement** is three releases, not two. The first is the one that gets forgotten:

1. **Make it optional:** a migration that removes the `NOT NULL`, or sets a default in MySQL. If the column is required and this is missing, every insert fails from release 2 until the drop. A migration that only says `DROP COLUMN` does not show whether the column is required, so include this step whenever you cannot see the definition. It is instant, and harmless if the column was already optional.
2. **Remove from code:** as step 5 above.
3. **Drop:** as step 6 above.

The SQL is in the column recipes: below for PostgreSQL, and in the reference for MySQL.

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

**Index.** `CONCURRENTLY` cannot run inside a transaction block, so turn off the tool's wrapper: Rails disable_ddl_transaction! in the migration class, Django `atomic = False` with `AddIndexConcurrently`, Alembic `autocommit_block()`, Flyway `executeInTransaction=false`, Knex `config = { transaction: false }`. For other tools, check their docs. Put it in its own migration.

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

**Send these statements one at a time, on the same connection.** Postgres runs a string that holds several statements as one transaction, even with the tool's wrapper off, so the build is refused. In code, give each statement its own call:

- Django: `AddIndexConcurrently`, or `RunSQL` with a list that has one statement per item. On PostgreSQL, Django does not split a single string.
- Rails and Alembic: one `execute` or `op.execute` per statement.
- A tool that sends the whole file as one string: put only the build in the file, and turn the timeouts off for that connection or role instead.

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

**Rename or replace a column.** Four releases. Copy this whole block into the report as the rollout and rollback, and change only the names, the type and the key. The `Code:` and `Wait:` lines matter as much as the SQL: without them people lose data or inserts fail. Leave out step 4a only if the new column may stay empty. Do not move it earlier: while the column is still optional, the original code can come back without its inserts failing.

````markdown
## Safe rollout

**Release 1: add the new column, write both**

Migration, runs before the code. `DROP NOT NULL` belongs here, not next to the drop: from release 3 the app no longer fills in `full_name`, and every insert would fail.
```sql
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ADD COLUMN display_name text;
ALTER TABLE users ALTER COLUMN full_name DROP NOT NULL;
```
Code: every insert and update writes both `full_name` and `display_name`. Reads still use `full_name`. The ORM model lists both columns as optional, and `display_name` stays optional until step 4a.

**Step 1b: backfill, outside the migration tool**

Wait: until every running instance has the release 1 code. Rows that older code writes after the backfill would have a missing or outdated `display_name`. `IS DISTINCT FROM` also catches rows that old code updated during the deploy. Repeat until it updates 0 rows:
```sql
UPDATE users SET display_name = full_name
WHERE id IN (
  SELECT id FROM users WHERE display_name IS DISTINCT FROM full_name
  ORDER BY id LIMIT 5000 FOR UPDATE SKIP LOCKED
);
```
This must return 0 before going on:
```sql
SELECT count(*) FROM users WHERE display_name IS DISTINCT FROM full_name;
```

**Release 2: read the new column**

Code: reads use `display_name`. Writes still fill in both.

**Release 3: stop using the old column**

Wait: until every running instance has the release 2 code. Code: nothing reads or writes `full_name`, and it is removed from the ORM model. If the tool generates a migration that drops it, hold that back for release 4.

**Release 4: make the new column required, then drop the old one**

Wait: until every running instance has the release 3 code.

**Step 4a: make `display_name` required, in three migration files**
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

**Step 4b: drop the old column, in its own migration file**
```sql
SET LOCAL lock_timeout = '5s';
ALTER TABLE users DROP COLUMN full_name;
```

## Rollback

- **From release 1 to the original code:** safe, because `display_name` is still optional. Rows written meanwhile have a missing or outdated `display_name`, so repeat step 1b, with its wait, before moving forward again.
- **From release 2 to 1, or 3 to 2:** safe.
- **From release 3 to anything before release 2:** rows written under release 3 have a missing or outdated `full_name`. Deploy the release 2 code everywhere first, then run this until it updates 0 rows, and only then go further back:
```sql
UPDATE users SET full_name = display_name
WHERE id IN (
  SELECT id FROM users WHERE full_name IS DISTINCT FROM display_name
  ORDER BY id LIMIT 5000 FOR UPDATE SKIP LOCKED
);
```
- **After step 4a:** the release 1, 2 and 3 code still works. The original code does not: it never fills in `display_name`, so its inserts fail.
- **After step 4b:** older code fails until `full_name` is added again and filled from `display_name`.
````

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
<Ordered steps with SQL and deploy boundaries. For each dropped column: release 1 makes it optional, release 2 removes it from code, release 3 drops it.>

## Rollback
<What cannot be undone, the state after a partial failure, and the down script if it is missing.>

## Before you run it
<At most three checks whose result could change the plan.>
```

Limits that keep it readable:

- **Impact and Fix:** two sentences each, plus SQL. Show each piece of SQL once; when there is a rollout, findings point to its step.
- **Rollback:** a few lines, only for what is irreversible, broken or missing, or for an order that matters. If the rollout stops writes, the rollback says so too.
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
- no code passes `CONCURRENTLY` in one string with another statement, such as a single `RunSQL` or `execute` call that also holds the `SET` lines
- no SQL block mixes statements that need separate transactions
- every rollout step has its complete SQL, and the word "recipe" appears nowhere, because the user cannot see one
- every other step that locks an existing table sets a short lock timeout, including each `ALTER` in a multi-step rewrite and in the Rollback section
- for each dropped column, the rollout contains the SQL that makes it optional, in a release before the code stops writing it. Look for that statement in your draft; if it is not there, add it, or say which definition you saw that makes it unnecessary
- that statement is never in the same file as the drop, the code stops using the column in an earlier release than the drop, and the drop itself is shown with its lock timeout
- if a column is renamed or replaced, the rollout is the four-release block, complete: `DROP NOT NULL` (or the MySQL default) in release 1, a line saying the release 1 code writes both columns, a line saying to wait for every instance before the backfill, the new column made `NOT NULL` only in release 4, and the drop after that in a file of its own. A direct rename is not the plan unless the user said the app will be stopped
- the rollback section is safe to follow on its own, by someone who reads nothing else: steps in order, with "stop writes" and "resume writes" where they are needed, and no promise that old code works on a schema where its inserts would fail
- if there is no down migration, that is a numbered finding, not only a line under Rollback
- every blocker and warning has a concrete fix, and the rollout does not reintroduce a problem you flagged
