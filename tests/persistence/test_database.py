from comfyui2api.services.admin import AdminStore


def test_should_preserve_messages_when_upgrading_chat_version_column(tmp_path):
    db = tmp_path / "old.sqlite3"
    store = AdminStore(db)
    store.open()
    with store.connection:
        store.connection.execute("ALTER TABLE chat_messages DROP COLUMN retry_floor")
        store.connection.execute(
            "INSERT INTO chat_sessions(id,created_at,updated_at) VALUES ('s', 'a', 'a')"
        )
        store.connection.execute(
            "INSERT INTO chat_messages VALUES ('s', 'm', 'user', 'a', 'a', ?)",
            ('{"text":"原始消息"}',),
        )
    store.close()
    for _ in range(2):
        store.open()
        try:
            columns = [
                row["name"]
                for row in store.connection.execute("PRAGMA table_info(chat_messages)")
            ]
            assert columns.count("retry_floor") == 1
            row = store.connection.execute(
                "SELECT message_json,retry_floor FROM chat_messages WHERE id='m' AND session_id='s'"
            ).fetchone()
            assert tuple(row) == ('{"text":"原始消息"}', 0)
            assert (
                store.connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            )
        finally:
            store.close()
