from dataclasses import dataclass
from sqlite3 import Connection

from editing.submission import set_submission_status
from review.coverage import CoverageError, check_coverage
from review.proofs import freeze_proof
from review.provenance import ProvenanceError, verify_provenance
from review.queue import load_review_packet


@dataclass(frozen=True)
class ReviewDecision:
    submission_id: str
    status: str
    reason: str | None
    code: str | None
    proof_id: str | None

    @property
    def http_status(self) -> int:
        return 422 if self.code is not None else 200


def create_review_decision_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS review_decisions (
        submission_number INTEGER PRIMARY KEY REFERENCES submissions(number),
        reason TEXT,
        code TEXT,
        proof_number INTEGER REFERENCES proofs(number)
    )''')


def review_submission(db: Connection, submission_id: str, action: str,
                      reason: str | None = None) -> ReviewDecision:
    if action not in ('approve', 'return'):
        raise ValueError('decision must be approve or return')
    if action == 'return' and not isinstance(reason, str):
        raise ValueError('a return decision requires a reason')
    packet = load_review_packet(db, submission_id)
    submission = packet.submission
    recorded = db.execute('''SELECT reason, code, 'P' || proof_number FROM review_decisions
        WHERE submission_number = ?''', (submission.number,)).fetchone()
    if recorded is not None:
        return ReviewDecision(submission_id, submission.status, *recorded)

    proof_number = None
    code = None
    if action == 'approve':
        reason = None
        try:
            check_coverage(packet.manuscript.window, (item.window for item in packet.texts))
            citations = verify_provenance(db, packet)
        except CoverageError as error:
            code, reason = 'coverage', str(error)
        except ProvenanceError as error:
            code, reason = 'provenance', str(error)
        else:
            proof_number = freeze_proof(db, packet, citations)

    status = 'returned' if proof_number is None else 'approved'
    db.execute('INSERT INTO review_decisions VALUES (?, ?, ?, ?)',
               (submission.number, reason, code, proof_number))
    set_submission_status(db, submission.number, status)
    proof_id = None if proof_number is None else f'P{proof_number}'
    return ReviewDecision(submission_id, status, reason, code, proof_id)
