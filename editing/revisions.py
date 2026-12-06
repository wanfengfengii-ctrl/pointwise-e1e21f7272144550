from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window
from contributions.lookup import require_transcript
from editing.manuscripts import Manuscript
from editing.passages import resolve_passage


@dataclass(frozen=True)
class SubmittedText:
    number: int
    passage_number: int
    position: int
    window: Window
    transcript_id: str
    text: str


@dataclass(frozen=True)
class PassageInput:
    window: Window
    transcript_id: str
    text: str


def create_submitted_text_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS submitted_texts (
        number INTEGER PRIMARY KEY,
        submission_number INTEGER NOT NULL REFERENCES submissions(number),
        passage_number INTEGER NOT NULL REFERENCES passages(number),
        position INTEGER NOT NULL,
        transcript_id TEXT NOT NULL REFERENCES transcripts(transcript_id),
        text TEXT NOT NULL,
        UNIQUE (submission_number, position)
    )''')


def store_submitted_texts(db: Connection, manuscript: Manuscript, submission_number: int,
                          segments: list[PassageInput]) -> None:
    for position, segment in enumerate(segments):
        require_transcript(db, segment.transcript_id)
        passage = resolve_passage(db, manuscript, segment.window)
        db.execute('''INSERT INTO submitted_texts
            (submission_number, passage_number, position, transcript_id, text)
            VALUES (?, ?, ?, ?, ?)''', (
            submission_number, passage.number, position, segment.transcript_id, segment.text,
        ))


def list_submitted_texts(db: Connection, submission_number: int) -> tuple[SubmittedText, ...]:
    rows = db.execute('''SELECT t.number, t.passage_number, t.position, p.start_ms, p.end_ms,
                                t.transcript_id, t.text
        FROM submitted_texts AS t JOIN passages AS p ON p.number = t.passage_number
        WHERE t.submission_number = ? ORDER BY t.position''', (submission_number,))
    return tuple(
        SubmittedText(number, passage, position, Window(int(start_ms), int(end_ms)), source, text)
        for number, passage, position, start_ms, end_ms, source, text in rows
    )
