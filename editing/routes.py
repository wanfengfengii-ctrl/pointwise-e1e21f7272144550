from sqlite3 import Connection

from contributions.intervals import make_window
from contributions.routes import require_id, require_text
from editing.manuscripts import create_manuscript
from editing.revisions import PassageInput
from editing.submission import submit_manuscript


def post_manuscript(db: Connection, body: dict) -> dict:
    manuscript = create_manuscript(
        db, require_id(body, 'manuscript_id'), require_id(body, 'recording_id'),
        make_window(body.get('start_ms'), body.get('end_ms')),
    )
    return {'manuscript_id': manuscript.manuscript_id}


def post_submission(db: Connection, manuscript_id: str, body: dict) -> dict:
    items = body.get('segments')
    if not isinstance(items, list):
        raise ValueError('segments must be an array')
    segments = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('each segment must be an object')
        segments.append(PassageInput(
            make_window(item.get('start_ms'), item.get('end_ms')),
            require_id(item, 'transcript_id'), require_text(item, 'text'),
        ))
    submission = submit_manuscript(db, manuscript_id, segments)
    return {'submission_id': submission.submission_id, 'status': submission.status}
