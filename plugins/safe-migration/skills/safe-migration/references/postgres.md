# PostgreSQL

Checked against the PostgreSQL 18 docs for `ALTER TABLE`, `CREATE INDEX` and `ALTER TYPE`. Version limits are noted where they matter.

## Lock basics

| Lock | Blocks reads | Blocks writes |
|---|---|---|
| ACCESS EXCLUSIVE | yes | yes |
| SHARE ROW EXCLUSIVE, SHARE | no | yes |
| SHARE UPDATE EXCLUSIVE | no | no (blocks other DDL and vacuum) |

`ALTER TABLE` takes ACCESS EXCLUSIVE unless noted. With several subcommands, the strictest lock applies to all. Locks last until the transaction ends.

Set `SET lock_timeout = '5s';` (`SET LOCAL` inside a transaction) and retry on failure. Without it, a waiting ALTER blocks all later queries on that table. It limits only the wait for a lock, not how long the lock is then held. `statement_timeout` is different: it also limits the running time, so do not set it low for validation.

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
| `DROP COLUMN` | Instant, data is lost, breaks code that still names it. ORMs often select every known column | Make it optional, remove it from code, then drop it in a later deploy; see the recipe in the main skill file |
| `ATTACH PARTITION` | Scans the attached table, and the default partition | Add a matching valid `CHECK` first |
| `VACUUM FULL`, `CLUSTER` | Rewrites under ACCESS EXCLUSIVE | `pg_repack` or similar |
| `REFRESH MATERIALIZED VIEW` | Blocks reads of the view | `CONCURRENTLY` (needs a unique index) |
| `UPDATE` / `DELETE` of a whole table | Holds row locks to commit, causes bloat and replica lag | Batches, each committed |

## Recipes

The recipes for indexes, foreign keys and checks, `NOT NULL`, and replacing or dropping a column are in the main skill file, under "PostgreSQL recipes". These are the rest. In these recipes, `SET LOCAL` assumes the tool wraps the file in a transaction. If it does not, use `SET`, because `SET LOCAL` does nothing there.

**Time zone.** Find out which zone the stored values are really in, from the code that writes them, and name it in both directions. The down needs the same clause. On a server ahead of UTC, unconverted UTC values come out earlier: with `Asia/Tokyo`, 10:00 is read as Tokyo time and becomes 01:00 UTC.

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

So the order is the same in both directions, and the review states both:

- **Rollout:** stop writes, run the up, deploy the new code, resume writes.
- **Rollback:** stop writes, run the down, deploy the old code, resume writes. Without the stop, anything written between the two steps is saved at the wrong time, with no error.

If writes cannot stop, add a new `timestamptz` column and use expand and contract. When every session that touches the column runs in UTC, nothing shifts, but check that rather than assume it.

**Unique.** Look for duplicates first. Deleting them is data loss and needs a decision from the user.

```sql
-- outside a transaction, sent on its own, timeouts off as in the index recipe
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
