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

**Start by running `pwd` and listing the files there.** The migration is in the user's message or under that directory. It is never under this skill's folder, which only holds the references, so do not build paths to the user's files from the skill's path. If a read is refused or a file is missing, the path is probably wrong: search for the file name under the working directory and open that path.

A review of files you never opened is a guess. If none can be read after that, say so first and give no verdict.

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
- Does the down itself lose data or lock a table? Dropping an added column discards everything written since the deploy.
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

1. **Expand:** add the new structure in a form the old code can ignore.
2. **Dual write:** deploy code that writes both old and new.
3. **Backfill:** copy existing rows in small committed batches, outside the schema migration, resumable if it stops.
4. **Switch:** verify the data, then deploy code that reads the new structure.
5. **Contract:** once rollback to the old code is no longer needed, drop the old structure in its own migration.

**Give every transaction its own SQL block, labelled with where it runs**, such as "migration file 2" or "outside a transaction". People paste a block into one file, and most tools wrap a file in one transaction. In Postgres this decides whether the rewrite is safe:

- `ADD CONSTRAINT ... NOT VALID` and `VALIDATE CONSTRAINT` never share a block. Together, the first lock is held for the whole scan.
- `CREATE INDEX CONCURRENTLY` gets a block of its own, outside a transaction, with `lock_timeout` and `statement_timeout` off. Do not apply a general "set a lock timeout on every step" rule to it.

**Write out the SQL of every rollout step in full**, with the real table and column names and its timeout line. A step described only in a sentence, such as "add the check, validate it, then set NOT NULL", loses the details that make it safe. The user cannot see this skill's files, so never send them to "the reference" or "the recipe": copy the SQL into the report.

Show where each deploy boundary falls, since merging the steps into one release brings the original risk back. Keep the fix proportional: a small, quiet table may only need a lock timeout.

If a step cannot be reversed, do not write a down script that pretends otherwise. Say it is irreversible, and what recovery relies on, such as a verified backup or a copy of the data.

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
- the verdict matches the highest severity
- you opened the reference, and every lock claim and rewrite matches it for this engine and version
- no SQL block mixes statements that need separate transactions
- every rollout step has its complete SQL, and nothing points to this skill's own files
- every other step that locks an existing table sets a short lock timeout, including each `ALTER` in a multi-step rewrite
- if there is no down migration, that is a numbered finding, not only a line under Rollback
- every blocker and warning has a concrete fix, and the rollout does not reintroduce a problem you flagged
