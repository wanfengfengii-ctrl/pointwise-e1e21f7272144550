from dataclasses import dataclass
from sqlite3 import Connection

from editing.manuscripts import get_manuscript, set_current_submission
from editing.revisions import PassageInput, store_submitted_texts


@dataclass(frozen=True)
class Submission:
    number: int
    manuscript_id: str
    status: str

    @property
    def submission_id(self) -> str:
        return f'S{self.number}'


def create_submission_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS submissions (
        number INTEGER PRIMARY KEY,
        manuscript_id TEXT NOT NULL REFERENCES manuscripts(manuscript_id),
        status TEXT NOT NULL CHECK (status IN ('pending', 'returned', 'approved'))
    )''')


def submit_manuscript(db: Connection, manuscript_id: str, segments: list[PassageInput]) -> Submission:
    manuscript = get_manuscript(db, manuscript_id)
    if manuscript is None:
        raise KeyError(f'unknown manuscript {manuscript_id}')
    cursor = db.execute("INSERT INTO submissions (manuscript_id, status) VALUES (?, 'pending')",
                        (manuscript_id,))
    number = cursor.lastrowid
    store_submitted_texts(db, manuscript, number, segments)
    set_current_submission(db, manuscript_id, number)
    return Submission(number, manuscript_id, 'pending')


def get_submission(db: Connection, submission_id: str) -> Submission | None:
    row = db.execute('''SELECT number, manuscript_id, status FROM submissions
        WHERE number = substr(?, 2) AND ('S' || number) = ?''',
        (submission_id, submission_id)).fetchone()
    return None if row is None else Submission(*row)


def set_submission_status(db: Connection, number: int, status: str) -> None:
    db.execute('UPDATE submissions SET status = ? WHERE number = ?', (status, number))
