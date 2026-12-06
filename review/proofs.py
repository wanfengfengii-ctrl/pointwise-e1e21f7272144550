from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window
from contributions.lookup import SourceCitation
from editing.submission import get_submission
from review.queue import ReviewPacket


@dataclass(frozen=True)
class ProofPassage:
    text_number: int
    passage_number: int
    window: Window
    text: str
    citation: SourceCitation


@dataclass(frozen=True)
class Proof:
    number: int
    manuscript_id: str
    recording_id: str
    window: Window
    passages: tuple[ProofPassage, ...]


class UnapprovedSubmission(Exception):
    pass


def create_proof_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS proofs (
        number INTEGER PRIMARY KEY,
        submission_number INTEGER NOT NULL UNIQUE REFERENCES submissions(number),
        manuscript_id TEXT NOT NULL REFERENCES manuscripts(manuscript_id),
        recording_id TEXT NOT NULL REFERENCES recordings(recording_id),
        start_ms TEXT NOT NULL,
        end_ms TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS proof_passages (
        proof_number INTEGER NOT NULL REFERENCES proofs(number),
        position INTEGER NOT NULL,
        text_number INTEGER NOT NULL REFERENCES submitted_texts(number),
        transcript_id TEXT NOT NULL REFERENCES transcripts(transcript_id),
        recording_id TEXT NOT NULL REFERENCES recordings(recording_id),
        contribution_id TEXT NOT NULL,
        source_start_ms TEXT NOT NULL,
        source_end_ms TEXT NOT NULL,
        PRIMARY KEY (proof_number, position)
    )''')


def freeze_proof(db: Connection, packet: ReviewPacket, citations: tuple[SourceCitation, ...]) -> int:
    manuscript = packet.manuscript
    cursor = db.execute('''INSERT INTO proofs
        (submission_number, manuscript_id, recording_id, start_ms, end_ms)
        VALUES (?, ?, ?, ?, ?)''', (
        packet.submission.number, manuscript.manuscript_id, manuscript.recording_id,
        str(manuscript.window.start_ms), str(manuscript.window.end_ms),
    ))
    number = cursor.lastrowid
    db.executemany('INSERT INTO proof_passages VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (
        (number, item.position, item.number, citation.transcript_id, citation.recording_id,
         citation.contribution_id, str(citation.window.start_ms), str(citation.window.end_ms))
        for item, citation in zip(packet.texts, citations, strict=True)
    ))
    return number


def get_proof(db: Connection, proof_id: str) -> Proof | None:
    row = db.execute('''SELECT number, manuscript_id, recording_id, start_ms, end_ms FROM proofs
        WHERE number = substr(?, 2) AND ('P' || number) = ?''', (proof_id, proof_id)).fetchone()
    if row is None:
        return None
    number, manuscript_id, recording_id, start_ms, end_ms = row
    rows = db.execute('''SELECT t.number, t.passage_number, p.start_ms, p.end_ms, t.text,
                               pp.transcript_id, pp.recording_id, pp.contribution_id,
                               pp.source_start_ms, pp.source_end_ms
        FROM proof_passages AS pp
        JOIN submitted_texts AS t ON t.number = pp.text_number
        JOIN passages AS p ON p.number = t.passage_number
        WHERE pp.proof_number = ? ORDER BY pp.position''', (number,))
    passages = tuple(
        ProofPassage(text_number, passage, Window(int(left), int(right)), text,
                     SourceCitation(source, recording, contribution, Window(int(sleft), int(sright))))
        for text_number, passage, left, right, text, source, recording, contribution, sleft, sright in rows
    )
    return Proof(number, manuscript_id, recording_id, Window(int(start_ms), int(end_ms)), passages)


def resolve_publishable_proof(db: Connection, proof_id: str) -> Proof:
    proof = get_proof(db, proof_id)
    if proof is not None:
        return proof
    submission = get_submission(db, proof_id)
    if submission is not None and submission.status != 'approved':
        raise UnapprovedSubmission(f'submission {proof_id} has no approved proof')
    raise KeyError(f'unknown proof {proof_id}')
