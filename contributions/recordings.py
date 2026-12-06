from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window


@dataclass(frozen=True)
class Recording:
    recording_id: str
    duration_ms: int

    @property
    def window(self) -> Window:
        return Window(0, self.duration_ms)


class RecordingConflict(Exception):
    pass


def create_recording_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS recordings (
        recording_id TEXT PRIMARY KEY NOT NULL,
        duration_ms TEXT NOT NULL
    )''')


def get_recording(db: Connection, recording_id: str) -> Recording | None:
    row = db.execute(
        'SELECT duration_ms FROM recordings WHERE recording_id = ?', (recording_id,)
    ).fetchone()
    return None if row is None else Recording(recording_id, int(row[0]))


def register_recording(db: Connection, recording_id: str, duration_ms: object) -> Recording:
    if type(duration_ms) is not int or duration_ms <= 0:
        raise ValueError('duration_ms must be a positive integer')
    existing = get_recording(db, recording_id)
    if existing is not None:
        if existing.duration_ms != duration_ms:
            raise RecordingConflict('recording_id already has a different duration')
        return existing
    db.execute('INSERT INTO recordings VALUES (?, ?)', (recording_id, str(duration_ms)))
    return Recording(recording_id, duration_ms)
