"""商業邏輯：候補遞補與站內通知。函式都接收既有連線，由呼叫端決定交易範圍。"""
from datetime import datetime, timedelta

import db

REMINDER_WINDOW = timedelta(hours=24)


def add_notification(conn, user_id, type_, message, event_id):
    """新增通知；回傳是否真的新增（提醒有唯一限制，重複時會被忽略）。"""
    cur = conn.execute(
        "INSERT OR IGNORE INTO notifications (user_id, event_id, type, message, created_at) VALUES (?,?,?,?,?)",
        (user_id, event_id, type_, message, db.now_stamp()),
    )
    return cur.rowcount > 0


def promote_waitlist(conn, event_id):
    """名額有空時，依候補順序自動遞補並通知。必須在寫入交易（BEGIN IMMEDIATE）內呼叫。回傳遞補人數。"""
    event = conn.execute("SELECT title, capacity FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        return 0
    promoted = 0
    while True:
        count = conn.execute("SELECT COUNT(*) FROM registrations WHERE event_id = ?", (event_id,)).fetchone()[0]
        if count >= event["capacity"]:
            break
        head = conn.execute(
            "SELECT id, user_id FROM waitlist WHERE event_id = ? ORDER BY id LIMIT 1", (event_id,)
        ).fetchone()
        if not head:
            break
        conn.execute("DELETE FROM waitlist WHERE id = ?", (head["id"],))
        conn.execute(
            "INSERT INTO registrations (event_id, user_id, created_at) VALUES (?,?,?)",
            (event_id, head["user_id"], db.now_stamp()),
        )
        add_notification(
            conn, head["user_id"], "promoted",
            f"好消息！「{event['title']}」有名額釋出，你已從候補自動遞補為正式報名。", event_id,
        )
        promoted += 1
    return promoted


def send_due_reminders(conn):
    """對「24 小時內開始」的活動，通知所有已報名者（每人每活動一次）。回傳本次新增的通知數。"""
    now = datetime.now()
    rows = conn.execute(
        "SELECT e.id, e.title, e.start_time, e.location, r.user_id FROM events e "
        "JOIN registrations r ON r.event_id = e.id WHERE e.start_time > ? AND e.start_time <= ?",
        (now.strftime(db.TIME_FMT), (now + REMINDER_WINDOW).strftime(db.TIME_FMT)),
    ).fetchall()
    sent = 0
    conn.execute("BEGIN")
    try:
        for r in rows:
            msg = (f"活動提醒：「{r['title']}」將於 {r['start_time'].replace('T', ' ')} "
                   f"在 {r['location']} 舉行，別忘了準時參加！")
            if add_notification(conn, r["user_id"], "reminder", msg, r["id"]):
                sent += 1
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return sent
