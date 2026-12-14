"""Persist completed chat turns and resolve references against the live library."""

from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


STORE = Path(__file__).resolve().parent / ".kb-data" / "chats.sqlite3"
MEMORY_TURNS = 4


class ChatChanged(Exception):
    """The conversation was changed or deleted during a request."""


@contextmanager
def connect():
    STORE.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(STORE)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL, created_at TEXT NOT NULL,
            question TEXT NOT NULL, answer TEXT NOT NULL, mode TEXT NOT NULL,
            scope TEXT, refs TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS chat_order ON turns(chat_id, id)")
        yield db


def list_chats():
    with connect() as db:
        rows = db.execute("""
            SELECT grouped.chat_id AS id, first.question AS title,
                   last.created_at AS updated_at, grouped.count AS turn_count
            FROM (SELECT chat_id, min(id) AS start, max(id) AS end, count(*) AS count
                  FROM turns GROUP BY chat_id) grouped
            JOIN turns first ON first.id = grouped.start
            JOIN turns last ON last.id = grouped.end
            ORDER BY grouped.end DESC
        """)
        return [{**dict(row), "title": " ".join(row["title"].split())[:100]} for row in rows]


def delete_chat(chat_id):
    with connect() as db:
        if not db.execute("DELETE FROM turns WHERE chat_id = ?", (chat_id,)).rowcount:
            raise KeyError(chat_id)


def scope_for(document):
    if document is None:
        return None
    return {"path": document["path"], "title": document["title"], "id": document.get("id")}


def fingerprint(section):
    return sha256((section.heading + "\0" + section.passage).encode()).hexdigest()


def save_turn(chat_id, previous, question, answer, mode, scope, citations, documents):
    owners = {doc["path"]: doc.get("id") for doc in documents}
    refs = [{"source": s.source, "digest": fingerprint(s),
             "upload": owners[s.source.split("#", 1)[0]]} for s in citations]
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if chat_id is not None:
            latest = db.execute("SELECT max(id) FROM turns WHERE chat_id = ?", (chat_id,)).fetchone()[0]
            if latest is None or latest != previous:
                raise ChatChanged()
        else:
            chat_id = uuid4().hex
        cursor = db.execute(
            """INSERT INTO turns (chat_id, created_at, question, answer, mode, scope, refs)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (chat_id, datetime.now(timezone.utc).isoformat(), question, answer, mode,
             json.dumps(scope, ensure_ascii=False), json.dumps(refs, ensure_ascii=False)),
        )
        return chat_id, cursor.lastrowid


def read_turns(chat_id, documents, *, recent=False):
    lookup = {section.source: (doc.get("id"), section)
              for doc in documents for section in doc["sections"]}
    with connect() as db:
        query = "SELECT * FROM turns WHERE chat_id = ? ORDER BY id DESC"
        rows = db.execute(query + " LIMIT ?", (chat_id, MEMORY_TURNS)) if recent else db.execute(query, (chat_id,))
        turns = []
        for row in rows:
            citations = []
            for ref in json.loads(row["refs"]):
                owner, section = lookup.get(ref["source"], (None, None))
                if section and owner == ref["upload"] and fingerprint(section) == ref["digest"]:
                    citations.append(asdict(section))
                else:
                    citations.append({"unavailable": True})
            turns.append({
                "id": row["id"], "question": row["question"], "answer": row["answer"],
                "created_at": row["created_at"], "scope": json.loads(row["scope"]),
                "search_mode": row["mode"], "citations": citations,
            })
    if not turns:
        raise KeyError(chat_id)
    return turns[::-1]


def memory_for(turns, scope):
    """Use only the most recent contiguous conversation in this document scope."""
    memory = []
    for turn in reversed(turns[-MEMORY_TURNS:]):
        if turn["scope"] != scope or any(c.get("unavailable") for c in turn["citations"]):
            break
        if turn["citations"]:
            memory.append({"question": turn["question"][:1000], "answer": turn["answer"][:1500]})
    return memory[::-1]
