#!/usr/bin/env python3
"""Move legacy inline media out of the ComfyUI2API SQLite database.

Run with the gateway stopped. A caller should make a database backup before
running this command; the script itself refuses to operate while the database
has an active WAL file with content because an open writer could corrupt the
migration.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import replace
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from comfyui2api.core.config import Settings  # noqa: E402
from comfyui2api.media.storage import externalize_inline_media  # noqa: E402


def _settings(data_dir: Path, db_path: Path) -> Settings:
    base = Settings.from_env()
    return replace(base, data_dir=data_dir, db_path=db_path)


def _load_json(raw: str | None) -> object:
    try:
        return json.loads(raw or "null")
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _relative_media_path(value: str | None, data_dir: Path) -> str | None:
    if not value:
        return value
    path = Path(str(value))
    if not path.is_absolute():
        return path.as_posix()
    try:
        return path.resolve().relative_to(data_dir.resolve()).as_posix()
    except ValueError:
        # Container-era rows commonly use /data as the mount point while the
        # host path is different. Preserve the known media subdirectories.
        for prefix in ("/data/",):
            if str(path).startswith(prefix):
                return str(path)[len(prefix):]
        return str(path)


def migrate(database: Path, data_dir: Path, max_logs: int = 1000) -> dict[str, int]:
    wal = Path(str(database) + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise RuntimeError(f"数据库 WAL 仍有未合并内容，请先停止网关：{wal}")
    settings = _settings(data_dir, database)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"迁移前 SQLite 完整性检查失败：{integrity}")
        connection.execute("PRAGMA foreign_keys=ON")
        task_rows = connection.execute("SELECT id, request_json FROM tasks").fetchall()
        log_rows = connection.execute(
            "SELECT id, task_id, input_json, normalized_json, ir_json, output_json FROM request_logs"
        ).fetchall()
        changed_tasks = 0
        changed_logs = 0

        for row in task_rows:
            value = _load_json(row["request_json"])
            if not isinstance(value, dict):
                continue
            transformed = externalize_inline_media(value, settings, str(row["id"]))
            encoded = _dump(transformed)
            if encoded != row["request_json"]:
                connection.execute("UPDATE tasks SET request_json=? WHERE id=?", (encoded, row["id"]))
                changed_tasks += 1
            current_path = connection.execute("SELECT video_path FROM tasks WHERE id=?", (row["id"],)).fetchone()[0]
            relative_path = _relative_media_path(current_path, data_dir)
            if relative_path != current_path:
                connection.execute("UPDATE tasks SET video_path=? WHERE id=?", (relative_path, row["id"]))

        for row in log_rows:
            # Keep legacy audit copies in their own directory. A log can have
            # a different media ordering from the task row; reusing
            # ``tasks/<task_id>/inputs/image-01`` here could overwrite the
            # task's durable input with an unrelated log field.
            task_id = "request-log-" + str(row["id"])
            updates: dict[str, str] = {}
            for column in ("input_json", "normalized_json", "ir_json", "output_json"):
                value = _load_json(row[column])
                if value is None:
                    continue
                # The helper accepts request-shaped objects. Lists and scalar
                # fields are still traversed safely by wrapping them.
                wrapped = value if isinstance(value, dict) else {"value": value}
                transformed = externalize_inline_media(wrapped, settings, task_id)
                result = transformed if isinstance(value, dict) else transformed.get("value")
                encoded = _dump(result)
                if encoded != (row[column] or ""):
                    updates[column] = encoded
            if updates:
                assignments = ", ".join(f"{key}=?" for key in updates)
                connection.execute(
                    f"UPDATE request_logs SET {assignments}, updated_at=datetime('now') WHERE id=?",
                    [*updates.values(), row["id"]],
                )
                changed_logs += 1

        connection.execute(
            """
            DELETE FROM request_logs
            WHERE rowid IN (
                SELECT rowid FROM request_logs
                ORDER BY created_at DESC, rowid DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (max(1, int(max_logs)),),
        )
        connection.commit()
        connection.execute("VACUUM")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"迁移后 SQLite 完整性检查失败：{integrity}")
        return {"tasks": changed_tasks, "request_logs": changed_logs}
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--max-request-logs", type=int, default=1000)
    args = parser.parse_args()
    result = migrate(args.database, args.data_dir, args.max_request_logs)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
