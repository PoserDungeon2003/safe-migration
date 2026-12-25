# PostgreSQL

Checked against the PostgreSQL 18 docs for `ALTER TABLE`, `CREATE INDEX` and `ALTER TYPE`. Version limits are noted where they matter.

## Lock basics

| Lock | Blocks reads | Blocks writes |
|---|---|---|
| ACCESS EXCLUSIVE | yes | yes |
| SHARE ROW EXCLUSIVE, SHARE | no | yes |
| SHARE UPDATE EXCLUSIVE | no | no (blocks other DDL and vacuum) |

`ALTER TABLE` takes ACCESS EXCLUSIVE unless noted. With several subcommands, the strictest lock applies to all. Locks last until the transaction ends.

Set `SET lock_timeout = '5s';` (`SET LOCAL` inside a transaction) and retry on failure. Without it, a waiting ALTER blocks all later queries on that table. `statement_timeout` is different: it also limits the running time, so do not set it low for validation.

**Exception: turn both timeouts off for `CREATE INDEX CONCURRENTLY`, `DROP INDEX CONCURRENTLY` and `REINDEX ... CONCURRENTLY`.** They wait for older transactions to finish, and `lock_timeout` counts that wait. One long transaction can then cancel the build and leave an INVALID index, so it is not safe to simply retry. Waiting is harmless here, because these commands do not block reads or writes.

## Statements

| Statement | Behaviour | Safer form |
|---|---|---|
| `ADD COLUMN` nullable, or with a non-volatile default | Metadata only. `now()` counts as non-volatile. Before PG 11, any default rewrites the table | Fine with a lock timeout |
| `ADD COLUMN` with a volatile default (`gen_random_uuid()`, `clock_timestamp()`), identity, `serial` or stored generated column | Rewrites table under ACCESS EXCLUSIVE | Add nullable, set default, backfill in batches |
| `ADD COLUMN ... NOT NULL` without default | Fails if the table has rows | Add nullable, backfill, then NOT NULL recipe |
| `SET NOT NULL` | Full scan under ACCESS EXCLUSIVE | NOT NULL recipe |
| `ALTER COLUMN TYPE` | Usually rewrites table and indexes under ACCESS EXCLUSIVE | New column with expand and contract |
| ...`varchar(n)` to larger `n` or to `text` | No rewrite | Fine with a lock timeout |
| ...`timestamp` to `timestamptz`, or back | **Shifts data silently:** without `USING`, values are read in the session time zone. Also a rewrite, unless that zone is UTC (PG 12+) | Time zone recipe |
| ...`int` to `bigint` | Rewrite. Check referencing columns and the sequence type too | New column, dual write, swap |
| `CREATE INDEX` | Blocks writes for the whole build | `CREATE INDEX CONCURRENTLY` |
| `DROP INDEX` | ACCESS EXCLUSIVE, brief | `DROP INDEX CONCURRENTLY` |
| `ADD FOREIGN KEY` | Scans under SHARE ROW EXCLUSIVE on **both** tables | `NOT VALID`, then `VALIDATE` |
| `ADD CHECK` | Full scan under ACCESS EXCLUSIVE | `NOT VALID`, then `VALIDATE` |
| `ADD UNIQUE` / `ADD PRIMARY KEY` | Builds index under ACCESS EXCLUSIVE | Build index concurrently, then `USING INDEX` |
| `RENAME` column or table | Instant, but breaks running code | Expand and contract; a view can cover a table rename |
| `DROP COLUMN` | Instant, data is lost, breaks code that still names it. ORMs often select every known column | Remove from code first, drop in a later deploy |
| `ATTACH PARTITION` | Scans the attached table, and the default partition | Add a matching valid `CHECK` first |
| `VACUUM FULL`, `CLUSTER` | Rewrites under ACCESS EXCLUSIVE | `pg_repack` or similar |
| `REFRESH MATERIALIZED VIEW` | Blocks reads of the view | `CONCURRENTLY` (needs a unique index) |
| `UPDATE` / `DELETE` of a whole table | Holds row locks to commit, causes bloat and replica lag | Batches, each committed |

## Recipes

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

Before starting, look for long-running transactions in `pg_stat_activity`, since the build waits for them.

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

**Time zone.** Find out which zone the stored values are really in, from the code that writes them, and name it in both directions. The down needs the same clause:

```sql
SET LOCAL lock_timeout = '5s';
ALTER TABLE events ALTER COLUMN happened_at TYPE timestamptz USING happened_at AT TIME ZONE 'UTC';
-- down
SET LOCAL lock_timeout = '5s';
ALTER TABLE events ALTER COLUMN happened_at TYPE timestamp USING happened_at AT TIME ZONE 'UTC';
```

The code that writes the column must change too, and neither order of deploying is safe while writes continue:

- Old code on the new column: a value without a zone is read in the session time zone.
- New code on the old column: drivers that send a zone-aware value as `timestamptz`, such as psycopg, have it converted to the session time zone first.

So stop writes, migrate, deploy the new code, then resume, and do the same for a rollback. If writes cannot stop, add a new `timestamptz` column and use expand and contract. When every session that touches the column runs in UTC, nothing shifts, but check that rather than assume it.

**Unique.** Look for duplicates first. Deleting them is data loss and needs a decision from the user.

```sql
-- outside a transaction, timeouts off as in the index recipe
CREATE UNIQUE INDEX CONCURRENTLY users_email_key ON users (email);
```

```sql
-- next migration file
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ADD CONSTRAINT users_email_key UNIQUE USING INDEX users_email_key;
```

**Backfill.** Run outside the migration, repeat until no rows are updated, and pause if replicas lag:

```sql
UPDATE users SET status = 'active'
WHERE id IN (SELECT id FROM users WHERE status IS NULL ORDER BY id LIMIT 5000 FOR UPDATE SKIP LOCKED);
```

Skipped rows can remain, so finish by checking that the count of unfilled rows is zero.

## Rollback notes

- Most DDL is transactional, so a failed wrapped migration leaves nothing behind. Concurrent operations and `VALIDATE` in separate steps do not have that protection.
- Enum values cannot be removed with `ALTER TYPE`; undoing `ADD VALUE` means recreating the type. Inside a transaction, the new value cannot be used until commit.
- `TRUNCATE` can be rolled back only before commit, and `CASCADE` empties referencing tables too.
- After `bigint` replaces `int`, the way back fails once values exceed the `int` range.
