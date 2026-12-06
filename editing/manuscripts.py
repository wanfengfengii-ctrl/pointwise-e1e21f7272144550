from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window, contains_window
from contributions.lookup import require_recording


@dataclass(frozen=True)
class Manuscript:
    manuscript_id: str
    recording_id: str
    window: Window
    current_submission_number: int | None = None


class ManuscriptConflict(Exception):
    pass


def create_manuscript_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS manuscripts (
        manuscript_id TEXT PRIMARY KEY NOT NULL,
        recording_id TEXT NOT NULL REFERENCES recordings(recording_id),
        start_ms TEXT NOT NULL,
        end_ms TEXT NOT NULL,
        current_submission_number INTEGER REFERENCES submissions(number)
    )''')


def get_manuscript(db: Connection, manuscript_id: str) -> Manuscript | None:
    row = db.execute('''SELECT recording_id, start_ms, end_ms, current_submission_number
        FROM manuscripts WHERE manuscript_id = ?''', (manuscript_id,)).fetchone()
    if row is None:
        return None
    recording_id, start_ms, end_ms, current = row
    return Manuscript(manuscript_id, recording_id, Window(int(start_ms), int(end_ms)), current)


def create_manuscript(db: Connection, manuscript_id: str, recording_id: str,
                      window: Window) -> Manuscript:
    existing = get_manuscript(db, manuscript_id)
    if existing is not None:
        if existing.recording_id != recording_id or existing.window != window:
            raise ManuscriptConflict('manuscript_id already identifies a different recording or window')
        return existing
    recording = require_recording(db, recording_id)
    if not contains_window(recording.window, window):
        raise ValueError('manuscript window exceeds the recording')
    db.execute('''INSERT INTO manuscripts (manuscript_id, recording_id, start_ms, end_ms)
        VALUES (?, ?, ?, ?)''', (manuscript_id, recording_id, str(window.start_ms), str(window.end_ms)))
    return Manuscript(manuscript_id, recording_id, window)


def set_current_submission(db: Connection, manuscript_id: str, submission_number: int) -> None:
    db.execute('UPDATE manuscripts SET current_submission_number = ? WHERE manuscript_id = ?',
               (submission_number, manuscript_id))
