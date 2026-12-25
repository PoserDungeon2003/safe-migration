# MySQL / MariaDB

Checked against the MySQL 8.4 docs for InnoDB online DDL. MariaDB and Aurora differ in what is instant, so check their docs before relying on a row here.

## Basics

- **DDL cannot be rolled back.** Each DDL statement commits implicitly, even inside `BEGIN`. If statement 3 of 5 fails, 1 and 2 stay. Prefer one DDL statement per migration, and describe the partial state in the review.
- **Every ALTER needs a metadata lock**, even an instant one. One open transaction on the table makes the ALTER wait, and all new queries wait behind it. The default `lock_wait_timeout` is a year, so set it: `SET SESSION lock_wait_timeout = 5;`. (`innodb_lock_wait_timeout` covers row locks only.)
- **State the algorithm** so that MySQL fails instead of silently copying the table: `ALGORITHM=INSTANT`, or `ALGORITHM=INPLACE, LOCK=NONE`. Do not combine `INSTANT` with a `LOCK` clause other than `DEFAULT`.
- **Replicas:** a long online ALTER runs again on each replica after the primary finishes, causing lag of similar length.

## Statements

"Writes" means whether other sessions can write during the operation.

| Operation | Method | Writes | Safer form |
|---|---|---|---|
| Add column | INSTANT; last position only before 8.0.29; rebuild on 5.7 | yes | State `ALGORITHM=INSTANT` |
| Add auto-increment column | Rebuild | no | Online schema change tool |
| Drop column | INSTANT from 8.0.29, else in-place rebuild (slow, but not a COPY) | yes, by default | Data is lost. Make it optional, remove it from code, then drop it in a later deploy; see the recipe |
| Rename column | INSTANT from 8.0.28, else in place | yes | Breaks running code; expand and contract |
| Set or drop default | INSTANT | yes | Fine |
| **Change data type** (including `INT` to `BIGINT`) | **COPY** | **no** | Online schema change tool, or new column |
| Extend `VARCHAR` | In place while the length prefix stays the same size; COPY when crossing from under 256 bytes to 256 or more | yes / no | Count bytes, not characters: `utf8mb4` uses up to 4 each, so with `utf8mb4` any change from 63 or fewer to 64 or more is a COPY, such as `VARCHAR(20)` to `VARCHAR(64)`. Work out both byte sizes before calling it in place, and state `ALGORITHM=INPLACE, LOCK=NONE` |
| Shrink `VARCHAR` | COPY | no | Truncates if strict mode is off, fails if on |
| `NULL` to `NOT NULL` | In place rebuild; needs strict mode; fails if NULLs exist | yes | Backfill first |
| Append `ENUM` value at the end | INSTANT, if storage size is unchanged | yes | Fine |
| Insert, reorder or remove `ENUM` value | COPY | no | Append only |
| Add secondary index | In place | yes | State `LOCK=NONE` |
| Add FULLTEXT or SPATIAL index | In place | no | Quiet period |
| Drop index | In place, metadata only | yes | `ALTER INDEX ... INVISIBLE` first; easy to undo |
| Add primary key | Rebuild | yes | Expensive; plan disk space |
| Drop primary key alone | COPY | no | Drop and add in one statement |
| **Add foreign key** | **COPY** with `foreign_key_checks=1` | **no** | See below |
| Convert character set | Rebuild | no | Online schema change tool; check index length and data |
| Add STORED generated column | COPY | no | VIRTUAL is instant |

Instant add and drop use up row versions: 64 per table, 255 from 9.1.0. After that, instant fails until the table is rebuilt.

`LOCK=NONE` is refused when the table has foreign keys with `ON ... CASCADE` or `ON ... SET NULL`.

## Recipes

**Foreign key.** With `SET SESSION foreign_key_checks = 0` it can be added in place, but existing rows are never checked and the constraint may already be broken. Look for orphans before and after:

```sql
SELECT o.id FROM orders o LEFT JOIN users u ON u.id = o.user_id
WHERE o.user_id IS NOT NULL AND u.id IS NULL LIMIT 10;
```

**Large table changes that copy.** Suggest `gh-ost` or `pt-online-schema-change`. They copy in chunks and swap at the end. Mention limits: gh-ost does not support foreign keys, and pt-osc needs `--alter-foreign-keys-method` and uses triggers. Both need free disk space for a second copy.

**Replace, rename or drop a column.** Four releases, in this order. To drop a column with no replacement, use three: release 1 is only the `SET DEFAULT` migration, release 2 removes the column from code, release 3 drops it. The default must be there before the app stops writing the column. Put each `ALTER` in its own migration.

```sql
-- release 1, migration 1: add the new column
SET SESSION lock_wait_timeout = 5;
ALTER TABLE users ADD COLUMN display_name VARCHAR(100) NULL, ALGORITHM=INSTANT;
```

```sql
-- release 1, migration 2: only if the old column is NOT NULL without a default.
-- A default is instant; making the column nullable would rebuild the table.
SET SESSION lock_wait_timeout = 5;
ALTER TABLE users ALTER COLUMN full_name SET DEFAULT '', ALGORITHM=INSTANT;
```

Release 1 code writes both columns and still reads the old one. Backfill only when every running instance has it, because rows written by older code after the backfill would stay empty. Check that none are left before release 2. Release 2 code reads the new column and still writes both. Release 3 code neither reads nor writes `full_name`, and it is gone from the ORM model. Without the default from release 1, every insert would fail from here on in strict mode.

```sql
-- release 4, migration: only when every running instance has the release 3 code
SET SESSION lock_wait_timeout = 5;
ALTER TABLE users DROP COLUMN full_name, ALGORITHM=INSTANT;  -- before 8.0.29: ALGORITHM=INPLACE, LOCK=NONE
```

`TEXT`, `BLOB` and `JSON` columns cannot take a literal default. From 8.0.13 they can take an expression in brackets, such as `DEFAULT (JSON_OBJECT())` for JSON. Otherwise make the column nullable, which rebuilds the table in place.

**Backfill.** Walk the primary key in ranges with a commit for each batch, outside the migration. Avoid one large `UPDATE`: it holds row locks, grows undo, and lags replicas.

```sql
UPDATE users SET status = 'active' WHERE id > :last AND id <= :last + 5000 AND status IS NULL;
```

## Rollback notes

- Look up each down statement in the table above, just like the up. Undoing a shrink is an extend, which can be a COPY; undoing an extend is a shrink, which always is.
- Write the down in reverse order, and consider guards so it works from a partial state. MySQL has no `DROP COLUMN IF EXISTS`; MariaDB does.
- `TRUNCATE` is DDL and commits immediately.
- Killing a long ALTER triggers its own cleanup, which can take a long time.
