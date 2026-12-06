import argparse
from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs, unquote, urlsplit

from contributions.recordings import RecordingConflict, create_recording_schema
from contributions.routes import post_recording, post_transcript, require_id, require_text
from contributions.transcripts import TranscriptConflict, create_transcript_schema
from editing.manuscripts import ManuscriptConflict, create_manuscript_schema
from editing.passages import create_passage_schema
from editing.revisions import create_submitted_text_schema
from editing.routes import post_manuscript, post_submission
from editing.submission import create_submission_schema
from publication.current import create_current_schema
from publication.editions import create_edition_schema
from publication.release import release_edition
from publication.requests import ReleaseConflict, create_release_request_schema
from reading.bookstore import (
    ReadingConflict,
    create_reading_schema,
    get_reading_switch,
    post_handoff,
    post_reading_card,
    post_reading_switch,
)
from reading.routes import get_current_reading, get_fixed_reading
from reading.station import StationConfig
from review.decisions import create_review_decision_schema, review_submission
from review.proofs import UnapprovedSubmission, create_proof_schema


class BadRequest(ValueError):
    pass


def _connect(database: Path | str) -> sqlite3.Connection:
    db = sqlite3.connect(database)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(database: Path | str) -> None:
    with closing(_connect(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        create_recording_schema(db)
        create_transcript_schema(db)
        create_manuscript_schema(db)
        create_passage_schema(db)
        create_submission_schema(db)
        create_submitted_text_schema(db)
        create_proof_schema(db)
        create_review_decision_schema(db)
        create_edition_schema(db)
        create_release_request_schema(db)
        create_current_schema(db)
        create_reading_schema(db)


def _get(db: sqlite3.Connection, path: str, query: dict[str, list[str]]) -> tuple[int, dict]:
    if path == '/editions/current':
        return 200, get_current_reading(db, query)
    parts = path.split('/')
    if len(parts) == 3 and parts[1] == 'editions' and parts[2]:
        return 200, get_fixed_reading(db, unquote(parts[2]), query)
    if len(parts) == 3 and parts[1] == 'reading-switches' and parts[2]:
        return get_reading_switch(db, unquote(parts[2]))
    raise KeyError('unknown endpoint')


def _post(db: sqlite3.Connection, path: str, body: dict,
          station: StationConfig) -> tuple[int, dict]:
    if path == '/recordings':
        return 200, post_recording(db, body)
    if path == '/transcripts':
        return 200, post_transcript(db, body)
    if path == '/manuscripts':
        return 200, post_manuscript(db, body)
    if path == '/editions':
        receipt = release_edition(db, require_id(body, 'request_id'), require_id(body, 'proof_id'))
        return 200, {'edition_id': receipt.edition_id}
    if path == '/reading-switches':
        return post_reading_switch(db, station, body)
    if path == '/reading-cards':
        return post_reading_card(db, station, body)
    if path == '/internal/reading-handoff':
        return post_handoff(db, station, body)
    parts = path.split('/')
    if len(parts) == 4 and parts[2]:
        identifier = unquote(parts[2])
        if parts[1] == 'manuscripts' and parts[3] == 'submissions':
            return 200, post_submission(db, identifier, body)
        if parts[1] == 'submissions' and parts[3] == 'review':
            action = require_text(body, 'decision')
            reason = require_text(body, 'reason') if action == 'return' else None
            decision = review_submission(db, identifier, action, reason)
            return decision.http_status, asdict(decision)
    raise KeyError('unknown endpoint')


def _reject_constant(value: str) -> None:
    raise ValueError(f'{value} is not a JSON value')


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._handle(write=False)

    def do_POST(self) -> None:
        self._handle(write=True)

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get('Content-Length', ''))
            if length <= 0:
                raise ValueError('body is empty')
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError('incomplete body')
            body = json.loads(data.decode('utf-8'), parse_constant=_reject_constant)
        except ValueError as error:
            raise BadRequest('expected a UTF-8 JSON request body') from error
        if not isinstance(body, dict):
            raise ValueError('request body must be an object')
        return body

    def _handle(self, *, write: bool) -> None:
        try:
            target = urlsplit(self.path)
            body = self._read_body() if write else None
            with closing(_connect(self.server.database)) as db, db:
                if write:
                    db.execute('BEGIN IMMEDIATE')
                    status, response = _post(db, target.path, body, self.server.station)
                else:
                    db.execute('BEGIN')
                    query = parse_qs(target.query, keep_blank_values=True)
                    status, response = _get(db, target.path, query)
        except BadRequest as error:
            status, response = 400, {'error': str(error)}
        except KeyError as error:
            status, response = 404, {'error': str(error.args[0])}
        except (RecordingConflict, TranscriptConflict, ManuscriptConflict,
                ReleaseConflict, UnapprovedSubmission, ReadingConflict) as error:
            status, response = 409, {'error': str(error)}
        except ValueError as error:
            status, response = 422, {'error': str(error)}
        except sqlite3.Error as error:
            self.log_error('database request failed: %s', error)
            status, response = 500, {'error': 'database request failed'}
        except Exception as error:  # noqa: BLE001 - never drop the connection without JSON
            self.log_error('request failed: %s', error)
            status, response = 500, {'error': 'internal server error'}
        data = json.dumps(response, ensure_ascii=True).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ArchiveServer(ThreadingHTTPServer):
    def __init__(self, database: Path | str, port: int,
                 station: StationConfig | None = None):
        self.database = database
        self.station = station if station is not None else StationConfig.from_env()
        super().__init__(('127.0.0.1', port), Handler)


def make_server(database: Path | str, port: int = 0,
                station: StationConfig | None = None) -> ArchiveServer:
    initialize_database(database)
    return ArchiveServer(database, port, station)


def main() -> int:
    parser = argparse.ArgumentParser(description='Serve the archive on localhost')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    with make_server(args.db, args.port) as server:
        print(f'Listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
