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
| Drop column | INSTANT from 8.0.29, else in-place rebuild (slow, but not a COPY) | yes, by default | Data is lost; remove from code first |
| Rename column | INSTANT from 8.0.28, else in place | yes | Breaks running code; expand and contract |
| Set or drop default | INSTANT | yes | Fine |
| **Change data type** (including `INT` to `BIGINT`) | **COPY** | **no** | Online schema change tool, or new column |
| Extend `VARCHAR` | In place while the length prefix stays the same size; COPY when crossing from under 256 bytes to 256 or more | yes / no | Count bytes, not characters: `utf8mb4` uses up to 4 each, so `VARCHAR(63)` to `VARCHAR(64)` crosses it |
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

**Backfill.** Walk the primary key in ranges with a commit for each batch, outside the migration. Avoid one large `UPDATE`: it holds row locks, grows undo, and lags replicas.

```sql
UPDATE users SET status = 'active' WHERE id > :last AND id <= :last + 5000 AND status IS NULL;
```

## Rollback notes

- Write the down in reverse order, and consider guards so it works from a partial state. MySQL has no `DROP COLUMN IF EXISTS`; MariaDB does.
- `TRUNCATE` is DDL and commits immediately.
- Killing a long ALTER triggers its own cleanup, which can take a long time.
