"""In-app notification center. Notifications target a specific username
and/or a role (broadcast to everyone with that role)."""

from core import db


def notify(message: str, ntype: str, username: str = None, role: str = None) -> None:
    db.execute(
        "INSERT INTO notifications (username, role, message, ntype, created_at, read) VALUES (?, ?, ?, ?, ?, 0)",
        (username, role, message, ntype, db.now_iso()),
    )


def for_user(username: str, role: str, limit: int = 50):
    return db.query(
        """SELECT * FROM notifications
           WHERE username = ? OR role = ? OR (username IS NULL AND role IS NULL)
           ORDER BY created_at DESC LIMIT ?""",
        (username, role, limit),
    )


def unread_count(username: str, role: str) -> int:
    row = db.query_one(
        """SELECT COUNT(*) AS c FROM notifications
           WHERE (username = ? OR role = ? OR (username IS NULL AND role IS NULL)) AND read = 0""",
        (username, role),
    )
    return row["c"] if row else 0


def mark_read(notification_id: int) -> None:
    db.execute("UPDATE notifications SET read = 1 WHERE id = ?", (notification_id,))


def mark_all_read(username: str, role: str) -> None:
    db.execute(
        "UPDATE notifications SET read = 1 WHERE username = ? OR role = ? OR (username IS NULL AND role IS NULL)",
        (username, role),
    )
