"""SQLite persistence for conversation state, shipment timeline and ops records."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from backend.conversation.models import ConversationState


class SQLiteConversationStore:
    def __init__(self, path: str | Path = "data/conversations.sqlite3"):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _init_db(self) -> None:
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    awb TEXT NOT NULL,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    state_json TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS shipment_timeline (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    awb TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_timeline_awb ON shipment_timeline(awb, id)")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_conversations_awb_status "
                "ON conversations(awb, status, updated_at)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS ops_cases (
                    conversation_id TEXT PRIMARY KEY,
                    assigned_to TEXT,
                    claimed_at TEXT,
                    resolved_at TEXT,
                    resolution TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS ops_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    operator_id TEXT NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_ops_notes_conversation "
                "ON ops_notes(conversation_id, id)"
            )

    def save(self, state: ConversationState) -> None:
        payload = json.dumps(state.to_dict(), ensure_ascii=False)
        with self._connect() as db:
            db.execute(
                """INSERT INTO conversations (conversation_id, awb, status, state_json)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(conversation_id) DO UPDATE SET
                     awb=excluded.awb, status=excluded.status,
                     updated_at=CURRENT_TIMESTAMP, state_json=excluded.state_json""",
                (state.conversation_id, state.awb, state.status, payload),
            )

    def load(self, conversation_id: str) -> ConversationState | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT state_json FROM conversations WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
        return self._decode(row["state_json"]) if row else None

    def load_all(self) -> list[ConversationState]:
        with self._connect() as db:
            rows = db.execute("SELECT state_json FROM conversations ORDER BY updated_at").fetchall()
        return [self._decode(row["state_json"]) for row in rows]

    def list_ops_cases(self, status: str | None = "human_takeover") -> list[dict[str, Any]]:
        sql = """SELECT c.state_json, c.updated_at, o.assigned_to, o.claimed_at,
                        o.resolved_at, o.resolution
                 FROM conversations c LEFT JOIN ops_cases o
                   ON o.conversation_id=c.conversation_id"""
        params: tuple[Any, ...] = ()
        if status:
            sql += " WHERE c.status=?"
            params = (status,)
        sql += " ORDER BY c.updated_at DESC"
        with self._connect() as db:
            rows = db.execute(sql, params).fetchall()
        result = []
        for row in rows:
            state = self._decode(row["state_json"])
            result.append({
                "conversation_id": state.conversation_id,
                "awb": state.awb,
                "status": state.status,
                "stage": state.stage,
                "last_intent": state.last_intent,
                "updated_at": row["updated_at"],
                "assigned_to": row["assigned_to"],
                "claimed_at": row["claimed_at"],
                "resolved_at": row["resolved_at"],
                "resolution": row["resolution"],
                "reason_code": state.ndr.get("reason_code"),
                "brand": state.ndr.get("brand"),
            })
        return result

    def claim_ops_case(self, conversation_id: str, operator_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            exists = db.execute(
                "SELECT 1 FROM conversations WHERE conversation_id=?", (conversation_id,)
            ).fetchone()
            if not exists:
                return None
            row = db.execute(
                "SELECT assigned_to, claimed_at FROM ops_cases WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
            if row and row["assigned_to"] not in (None, operator_id):
                raise ValueError("Case is already claimed by another operator")
            db.execute(
                """INSERT INTO ops_cases (conversation_id, assigned_to, claimed_at)
                   VALUES (?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(conversation_id) DO UPDATE SET
                     assigned_to=excluded.assigned_to,
                     claimed_at=COALESCE(ops_cases.claimed_at, CURRENT_TIMESTAMP),
                     updated_at=CURRENT_TIMESTAMP""",
                (conversation_id, operator_id),
            )
            claimed = db.execute(
                "SELECT assigned_to, claimed_at FROM ops_cases WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
        return {"assigned_to": claimed["assigned_to"], "claimed_at": claimed["claimed_at"]}

    def add_ops_note(self, conversation_id: str, operator_id: str, note: str) -> dict[str, Any]:
        with self._connect() as db:
            db.execute(
                "INSERT INTO ops_notes (conversation_id, operator_id, note) VALUES (?, ?, ?)",
                (conversation_id, operator_id, note),
            )
            row = db.execute(
                "SELECT id, created_at FROM ops_notes WHERE id=last_insert_rowid()"
            ).fetchone()
        return {"id": row["id"], "operator_id": operator_id, "note": note,
                "created_at": row["created_at"]}

    def ops_notes(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT id, operator_id, note, created_at FROM ops_notes
                   WHERE conversation_id=? ORDER BY id""", (conversation_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def resolve_ops_case(self, conversation_id: str, operator_id: str, resolution: str) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT assigned_to FROM ops_cases WHERE conversation_id=?", (conversation_id,)
            ).fetchone()
            if not row or row["assigned_to"] != operator_id:
                return False
            db.execute(
                """UPDATE ops_cases SET resolved_at=CURRENT_TIMESTAMP, resolution=?,
                   updated_at=CURRENT_TIMESTAMP WHERE conversation_id=?""",
                (resolution, conversation_id),
            )
        return True

    def reconcile_successful_actions(self) -> list[tuple[str, str]]:
        repaired: list[tuple[str, str]] = []
        with self._connect() as db:
            rows = db.execute(
                """SELECT c.conversation_id, c.awb, c.state_json FROM conversations c
                   WHERE c.status='active' AND EXISTS (
                     SELECT 1 FROM shipment_timeline t
                     WHERE t.conversation_id=c.conversation_id
                       AND t.event_type='tms_action_succeeded')"""
            ).fetchall()
            for row in rows:
                state = self._decode(row["state_json"])
                state.status = "resolved"
                state.stage = "closed"
                state.collected.pop("__pending_action", None)
                db.execute(
                    """UPDATE conversations SET status='resolved', updated_at=CURRENT_TIMESTAMP,
                       state_json=? WHERE conversation_id=?""",
                    (json.dumps(state.to_dict(), ensure_ascii=False), row["conversation_id"]),
                )
                repaired.append((row["awb"], row["conversation_id"]))
        for awb, conversation_id in repaired:
            self.add_event(awb, conversation_id, "conversation_resolved_reconciled",
                           {"reason": "successful TMS action already present in timeline"})
            self.supersede_other_active(awb, conversation_id)
        return repaired

    def find_active_by_awb(self, awb: str) -> ConversationState | None:
        with self._connect() as db:
            row = db.execute(
                """SELECT state_json FROM conversations WHERE awb=? AND status='active'
                   ORDER BY updated_at DESC, rowid DESC LIMIT 1""", (awb,)
            ).fetchone()
        return self._decode(row["state_json"]) if row else None

    def supersede_other_active(self, awb: str, keep_conversation_id: str) -> list[str]:
        changed: list[str] = []
        with self._connect() as db:
            rows = db.execute(
                """SELECT conversation_id, state_json FROM conversations
                   WHERE awb=? AND status='active' AND conversation_id<>?""",
                (awb, keep_conversation_id),
            ).fetchall()
            for row in rows:
                state = self._decode(row["state_json"])
                state.status = "superseded"
                state.stage = "closed"
                db.execute(
                    """UPDATE conversations SET status='superseded', updated_at=CURRENT_TIMESTAMP,
                       state_json=? WHERE conversation_id=?""",
                    (json.dumps(state.to_dict(), ensure_ascii=False), row["conversation_id"]),
                )
                changed.append(row["conversation_id"])
        for conversation_id in changed:
            self.add_event(awb, conversation_id, "conversation_superseded",
                           {"reason": "another conversation for this shipment is active or has completed"})
        return changed

    @staticmethod
    def _decode(raw: str) -> ConversationState:
        return ConversationState(**json.loads(raw))

    def add_event(self, awb: str, conversation_id: str, event_type: str,
                  detail: dict[str, Any] | None = None) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO shipment_timeline
                   (awb, conversation_id, event_type, detail_json) VALUES (?, ?, ?, ?)""",
                (awb, conversation_id, event_type, json.dumps(detail or {}, ensure_ascii=False)),
            )

    def timeline(self, awb: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_type, detail_json, created_at FROM shipment_timeline
                   WHERE awb=? ORDER BY id""", (awb,)
            ).fetchall()
        return [{"event_type": row["event_type"], "detail": json.loads(row["detail_json"]),
                 "created_at": row["created_at"]} for row in rows]
