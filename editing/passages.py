from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window, contains_window
from editing.manuscripts import Manuscript


@dataclass(frozen=True)
class Passage:
    number: int
    manuscript_id: str
    window: Window


def create_passage_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS passages (
        number INTEGER PRIMARY KEY,
        manuscript_id TEXT NOT NULL REFERENCES manuscripts(manuscript_id),
        start_ms TEXT NOT NULL,
        end_ms TEXT NOT NULL,
        UNIQUE (manuscript_id, start_ms, end_ms)
    )''')


def resolve_passage(db: Connection, manuscript: Manuscript, window: Window) -> Passage:
    if not contains_window(manuscript.window, window):
        raise ValueError('passage window exceeds the manuscript window')
    coordinates = (manuscript.manuscript_id, str(window.start_ms), str(window.end_ms))
    row = db.execute('''SELECT number FROM passages
        WHERE manuscript_id = ? AND start_ms = ? AND end_ms = ?''', coordinates).fetchone()
    if row is None:
        inserted = db.execute('''INSERT INTO passages (manuscript_id, start_ms, end_ms)
            VALUES (?, ?, ?)''', coordinates)
        number = inserted.lastrowid
    else:
        number = row[0]
    return Passage(number, manuscript.manuscript_id, window)
