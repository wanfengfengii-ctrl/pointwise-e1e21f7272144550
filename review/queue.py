from dataclasses import dataclass
from sqlite3 import Connection

from editing.manuscripts import Manuscript, get_manuscript
from editing.revisions import SubmittedText, list_submitted_texts
from editing.submission import Submission, get_submission


@dataclass(frozen=True)
class ReviewPacket:
    submission: Submission
    manuscript: Manuscript
    texts: tuple[SubmittedText, ...]


def load_review_packet(db: Connection, submission_id: str) -> ReviewPacket:
    submission = get_submission(db, submission_id)
    if submission is None:
        raise KeyError(f'unknown submission {submission_id}')
    manuscript = get_manuscript(db, submission.manuscript_id)
    if manuscript is None:
        raise RuntimeError('submission has no manuscript')
    return ReviewPacket(submission, manuscript, list_submitted_texts(db, submission.number))
