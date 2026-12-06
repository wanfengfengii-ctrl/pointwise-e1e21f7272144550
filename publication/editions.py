from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window
from contributions.lookup import SourceCitation
from publication.assemble import PublishedPassage
from review.proofs import Proof


@dataclass(frozen=True)
class Edition:
    number: int
    proof_number: int
    manuscript_id: str
    recording_id: str
    window: Window
    passages: tuple[PublishedPassage, ...]

    @property
    def edition_id(self) -> str:
        return f'E{self.number}'

    @property
    def proof_id(self) -> str:
        return f'P{self.proof_number}'


def create_edition_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS editions (
        number INTEGER PRIMARY KEY,
        proof_number INTEGER NOT NULL REFERENCES proofs(number)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS edition_passages (
        edition_number INTEGER NOT NULL REFERENCES editions(number),
        position INTEGER NOT NULL,
        text_number INTEGER NOT NULL REFERENCES submitted_texts(number),
        passage_number INTEGER NOT NULL REFERENCES passages(number),
        start_ms TEXT NOT NULL,
        end_ms TEXT NOT NULL,
        text TEXT NOT NULL,
        transcript_id TEXT NOT NULL REFERENCES transcripts(transcript_id),
        recording_id TEXT NOT NULL REFERENCES recordings(recording_id),
        contribution_id TEXT NOT NULL,
        source_start_ms TEXT NOT NULL,
        source_end_ms TEXT NOT NULL,
        PRIMARY KEY (edition_number, position)
    )''')


def save_edition(db: Connection, proof: Proof, passages: tuple[PublishedPassage, ...]) -> Edition:
    cursor = db.execute('INSERT INTO editions (proof_number) VALUES (?)', (proof.number,))
    number = cursor.lastrowid
    db.executemany('INSERT INTO edition_passages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', (
        (number, item.position, item.text_number, item.passage_number,
         str(item.window.start_ms), str(item.window.end_ms), item.text,
         item.citation.transcript_id, item.citation.recording_id, item.citation.contribution_id,
         str(item.citation.window.start_ms), str(item.citation.window.end_ms))
        for item in passages
    ))
    return Edition(number, proof.number, proof.manuscript_id, proof.recording_id, proof.window, passages)


def get_edition(db: Connection, edition_id: str) -> Edition | None:
    row = db.execute('''SELECT e.number, p.number, p.manuscript_id, p.recording_id, p.start_ms, p.end_ms
        FROM editions AS e JOIN proofs AS p ON p.number = e.proof_number
        WHERE e.number = substr(?, 2) AND ('E' || e.number) = ?''', (edition_id, edition_id)).fetchone()
    if row is None:
        return None
    number, proof_number, manuscript_id, recording_id, start_ms, end_ms = row
    rows = db.execute('''SELECT position, text_number, passage_number, start_ms, end_ms, text,
                                transcript_id, recording_id, contribution_id, source_start_ms, source_end_ms
        FROM edition_passages WHERE edition_number = ? ORDER BY position''', (number,))
    passages = tuple(
        PublishedPassage(position, text_number, passage, Window(int(left), int(right)), text,
                         SourceCitation(source, recording, contribution, Window(int(sleft), int(sright))))
        for position, text_number, passage, left, right, text, source, recording, contribution, sleft, sright in rows
    )
    return Edition(number, proof_number, manuscript_id, recording_id,
                   Window(int(start_ms), int(end_ms)), passages)
