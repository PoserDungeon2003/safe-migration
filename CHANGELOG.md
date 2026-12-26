# Changelog

All notable changes to `safe-migration` are documented here.

## [0.1.4] - 2026-12-26

### Fixed
- PostgreSQL: the index recipe now says to send each statement on its own. A `CREATE INDEX CONCURRENTLY` in the same string as its `SET` lines, such as one Django `RunSQL` string, is refused by Postgres.

## [0.1.3] - 2026-12-26

### Changed
- Reworded a few instructions that the Claude plugin directory refuses, such as a shell example and a settings folder path. The review itself works the same.
- MySQL: the check for orphan rows before adding a foreign key is a simpler query with the same result.

## [0.1.2] - 2026-12-26

### Changed
- The plugin now lives in `plugins/safe-migration/`, so installs no longer include the tests, scripts and repo docs. Install commands are the same.

### Added
- A plugin icon.

## [0.1.1] - 2026-12-25

### Added
- MySQL: partition operations, making a column nullable, dropping a foreign key and renaming a table.
- MySQL: when `ALGORITHM=INSTANT` is refused, such as on tables with a FULLTEXT index, and what to do instead.
- MySQL: how to archive a partition without counting its rows twice.

### Changed
- Dropping a column now has its own numbered steps, starting with making it optional, so that inserts keep working when the app stops writing it.
- Rollback advice now says when writes must stop, and how far back the app can safely go.
- Renaming a column is now one complete four-release plan, and a direct rename is only suggested when the app will be stopped. The new column is made required last, so earlier releases can be rolled back.
- MySQL: shrinking a `VARCHAR` is always a table copy, and a rollback should leave the column wide.

## [0.1.0] - 2026-12-25

### Added
- The `safe-migration` skill: reviews PostgreSQL and MySQL/MariaDB migrations for locks, data loss and broken rollbacks, and proposes a safe rollout.
- Reference tables checked against the PostgreSQL 18 and MySQL 8.4 docs.
- Packaging for Claude Code, Codex, other Agent Skills hosts and claude.ai.
