from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window, contains_window
from contributions.recordings import get_recording


@dataclass(frozen=True)
class Transcript:
    transcript_id: str
    recording_id: str
    contribution_id: str
    window: Window
    text: str


class TranscriptConflict(Exception):
    pass


def create_transcript_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS transcripts (
        transcript_id TEXT PRIMARY KEY NOT NULL,
        recording_id TEXT NOT NULL REFERENCES recordings(recording_id),
        contribution_id TEXT NOT NULL,
        start_ms TEXT NOT NULL,
        end_ms TEXT NOT NULL,
        text TEXT NOT NULL
    )''')


def get_transcript(db: Connection, transcript_id: str) -> Transcript | None:
    row = db.execute('''SELECT recording_id, contribution_id, start_ms, end_ms, text
        FROM transcripts WHERE transcript_id = ?''', (transcript_id,)).fetchone()
    if row is None:
        return None
    recording_id, contribution_id, start_ms, end_ms, text = row
    return Transcript(transcript_id, recording_id, contribution_id,
                      Window(int(start_ms), int(end_ms)), text)


def register_transcript(db: Connection, proposed: Transcript) -> Transcript:
    existing = get_transcript(db, proposed.transcript_id)
    if existing is not None:
        if existing != proposed:
            raise TranscriptConflict('transcript_id already has different registration data')
        return existing
    recording = get_recording(db, proposed.recording_id)
    if recording is None:
        raise KeyError(f'unknown recording {proposed.recording_id}')
    if not contains_window(recording.window, proposed.window):
        raise ValueError('transcript window exceeds the recording')
    db.execute('INSERT INTO transcripts VALUES (?, ?, ?, ?, ?, ?)', (
        proposed.transcript_id, proposed.recording_id, proposed.contribution_id,
        str(proposed.window.start_ms), str(proposed.window.end_ms), proposed.text,
    ))
    return proposed
