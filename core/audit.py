"""Append-only audit trail. Never exposes an UI path to edit or delete rows."""

from core import db


def log_action(username: str, action: str, entity: str, entity_id: str,
                prev_value=None, new_value=None) -> None:
    db.execute(
        """INSERT INTO audit_log (ts, username, action, entity, entity_id, prev_value, new_value)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (db.now_iso(), username or "system", action, entity, str(entity_id) if entity_id is not None else None,
         str(prev_value) if prev_value is not None else None, str(new_value) if new_value is not None else None),
    )


def get_log(limit: int = 500, username: str = None, action: str = None, entity: str = None):
    sql = "SELECT * FROM audit_log WHERE 1=1"
    params: list = []
    if username:
        sql += " AND username = ?"
        params.append(username)
    if action:
        sql += " AND action = ?"
        params.append(action)
    if entity:
        sql += " AND entity = ?"
        params.append(entity)
    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    return db.query(sql, tuple(params))
