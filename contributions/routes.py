from sqlite3 import Connection

from contributions.intervals import make_window
from contributions.recordings import register_recording
from contributions.transcripts import Transcript, register_transcript


def require_text(fields: dict, field: str) -> str:
    value = fields.get(field)
    if not isinstance(value, str):
        raise ValueError(f'{field} must be a string')
    value.encode('utf-8')
    return value


def require_id(fields: dict, field: str) -> str:
    value = require_text(fields, field)
    if not value.strip():
        raise ValueError(f'{field} must contain a non-whitespace character')
    return value


def post_recording(db: Connection, body: dict) -> dict:
    recording = register_recording(db, require_id(body, 'recording_id'), body.get('duration_ms'))
    return {'recording_id': recording.recording_id}


def post_transcript(db: Connection, body: dict) -> dict:
    proposed = Transcript(
        require_id(body, 'transcript_id'), require_id(body, 'recording_id'),
        require_id(body, 'contribution_id'),
        make_window(body.get('start_ms'), body.get('end_ms')), require_text(body, 'text'),
    )
    result = register_transcript(db, proposed)
    return {'transcript_id': result.transcript_id}
