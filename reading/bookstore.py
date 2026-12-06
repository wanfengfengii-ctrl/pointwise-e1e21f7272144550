"""Reading-book version switches and location cards.

A reading book (展读本) has one fixed starting draft (the edition every desk
published through the original entry, e.g. ``E1``) and at most one reviewed
final-draft replacement that shares the recording and the manuscript window.

Each desk keeps its own SQLite state.  The museum affairs desk accepts the
switch and hands the full target draft to the touring desk over HTTP.  While
a desk cannot determine the official draft it compares the two available
drafts window by window: a card is issued on the agreement basis only when
the whole intersecting ordered segments -- time codes, original text and the
complete named citation -- are identical.
"""

from dataclasses import dataclass
import json
import re
from sqlite3 import Connection
import time
from urllib.parse import quote

from contributions.intervals import Window, overlaps
from contributions.lookup import SourceCitation
from publication.assemble import assemble_passages
from publication.editions import Edition, get_edition
from reading.citations import render_citation
from reading.handoff import HANDOFF_PATH, get_json, post_json
from reading.station import StationConfig
from review.proofs import Proof, get_proof
from contributions.routes import require_id


class ReadingConflict(Exception):
    """A business number is reused with different parameters."""


def create_reading_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS reading_switch_records (
        switch_id TEXT PRIMARY KEY NOT NULL,
        book_id TEXT NOT NULL,
        proof_id TEXT NOT NULL,
        params_json TEXT NOT NULL,
        status TEXT NOT NULL,
        edition_id TEXT,
        bundle_json TEXT,
        created_at_ms INTEGER NOT NULL,
        updated_at_ms INTEGER NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS reading_book_states (
        book_id TEXT PRIMARY KEY NOT NULL,
        initial_edition_id TEXT NOT NULL,
        switch_id TEXT,
        status TEXT NOT NULL,
        formal_edition_id TEXT
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS reading_drafts (
        book_id TEXT NOT NULL,
        edition_id TEXT NOT NULL,
        switch_id TEXT NOT NULL,
        bundle_json TEXT NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (book_id, edition_id)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS reading_cards (
        card_id TEXT PRIMARY KEY NOT NULL,
        book_id TEXT NOT NULL,
        params_json TEXT NOT NULL,
        response_json TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL
    )''')


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


@dataclass(frozen=True)
class DraftSegment:
    window: Window
    text: str
    citation: SourceCitation


@dataclass(frozen=True)
class Draft:
    edition_id: str
    manuscript_id: str
    recording_id: str
    window: Window
    segments: tuple[DraftSegment, ...]


def _citation_from_dict(data: dict) -> SourceCitation:
    return SourceCitation(
        transcript_id=require_id(data, 'transcript_id'),
        recording_id=require_id(data, 'recording_id'),
        contribution_id=require_id(data, 'contribution_id'),
        window=Window(int(data['start_ms']), int(data['end_ms'])),
    )


def draft_from_bundle(bundle: dict) -> Draft:
    if not isinstance(bundle, dict):
        raise ValueError('draft bundle must be an object')
    raw_segments = bundle.get('segments')
    if not isinstance(raw_segments, list):
        raise ValueError('draft bundle segments must be an array')
    segments = []
    for item in raw_segments:
        if not isinstance(item, dict):
            raise ValueError('draft segment must be an object')
        window = Window(int(item['start_ms']), int(item['end_ms']))
        if not 0 <= window.start_ms < window.end_ms:
            raise ValueError('draft segment window is invalid')
        citation = _citation_from_dict(item.get('citation') or {})
        text = item['text']
        if not isinstance(text, str):
            raise ValueError('draft segment text must be a string')
        segments.append(DraftSegment(window, text, citation))
    return Draft(
        edition_id=require_id(bundle, 'edition_id'),
        manuscript_id=require_id(bundle, 'manuscript_id'),
        recording_id=require_id(bundle, 'recording_id'),
        window=Window(int(bundle['start_ms']), int(bundle['end_ms'])),
        segments=tuple(segments),
    )


def draft_from_edition(edition: Edition) -> Draft:
    return Draft(
        edition_id=edition.edition_id,
        manuscript_id=edition.manuscript_id,
        recording_id=edition.recording_id,
        window=edition.window,
        segments=tuple(
            DraftSegment(item.window, item.text, item.citation)
            for item in edition.passages
        ),
    )


def build_bundle(edition_id: str, proof: Proof) -> dict:
    return {
        'edition_id': edition_id,
        'proof_id': f'P{proof.number}',
        'manuscript_id': proof.manuscript_id,
        'recording_id': proof.recording_id,
        'start_ms': proof.window.start_ms,
        'end_ms': proof.window.end_ms,
        'segments': [
            {
                'start_ms': item.window.start_ms,
                'end_ms': item.window.end_ms,
                'text': item.text,
                'citation': {
                    'transcript_id': item.citation.transcript_id,
                    'recording_id': item.citation.recording_id,
                    'contribution_id': item.citation.contribution_id,
                    'start_ms': item.citation.window.start_ms,
                    'end_ms': item.citation.window.end_ms,
                },
            }
            for item in assemble_passages(proof)
        ],
    }


def next_formal_edition_id(initial_edition_id: str) -> str:
    match = re.fullmatch(r'(.*?)(\d+)$', initial_edition_id)
    if match is None:
        return f'{initial_edition_id}-2'
    return f'{match.group(1)}{int(match.group(2)) + 1}'


def parse_card_window(body: dict) -> Window | None:
    has_start = 'start_ms' in body
    has_end = 'end_ms' in body
    if not has_start and not has_end:
        return None
    if has_start != has_end:
        raise ValueError('start_ms and end_ms must be supplied together')
    start = body.get('start_ms')
    end = body.get('end_ms')
    if type(start) is not int or type(end) is not int:
        raise ValueError('start_ms and end_ms must be JSON integers')
    if not 0 <= start < end:
        raise ValueError('a card window requires 0 <= start_ms < end_ms')
    return Window(start, end)


def select_segments(segments: tuple[DraftSegment, ...],
                   window: Window | None) -> tuple[DraftSegment, ...]:
    if window is None:
        return segments
    return tuple(item for item in segments if overlaps(item.window, window))


def segment_key(item: DraftSegment) -> tuple:
    citation = item.citation
    return (
        item.window.start_ms, item.window.end_ms, item.text,
        citation.transcript_id, citation.recording_id, citation.contribution_id,
        citation.window.start_ms, citation.window.end_ms,
    )


def render_card(book_id: str, card_id: str, basis: str,
               edition_id: str | None, selected: tuple[DraftSegment, ...]) -> dict:
    return {
        'book_id': book_id,
        'card_id': card_id,
        'basis': basis,
        'edition_id': edition_id,
        'segments': [
            {
                'start_ms': item.window.start_ms,
                'end_ms': item.window.end_ms,
                'text': item.text,
                'citation': render_citation(item.citation),
            }
            for item in selected
        ],
        'text': '\n'.join(item.text for item in selected),
    }


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def _switch_row(db: Connection, switch_id: str) -> tuple | None:
    return db.execute('''SELECT switch_id, book_id, proof_id, params_json, status,
                                edition_id, bundle_json
                         FROM reading_switch_records WHERE switch_id = ?''',
                      (switch_id,)).fetchone()


def _book_state(db: Connection, book_id: str) -> tuple | None:
    return db.execute('''SELECT book_id, initial_edition_id, switch_id, status,
                                formal_edition_id
                         FROM reading_book_states WHERE book_id = ?''',
                      (book_id,)).fetchone()


def _upsert_book_state(db: Connection, book_id: str, initial_edition_id: str,
                       switch_id: str | None, status: str,
                       formal_edition_id: str | None) -> None:
    db.execute('''INSERT INTO reading_book_states
        (book_id, initial_edition_id, switch_id, status, formal_edition_id)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(book_id) DO UPDATE SET
            initial_edition_id = excluded.initial_edition_id,
            switch_id = excluded.switch_id,
            status = excluded.status,
            formal_edition_id = excluded.formal_edition_id''',
        (book_id, initial_edition_id, switch_id, status, formal_edition_id))


def _upsert_draft(db: Connection, book_id: str, edition_id: str, switch_id: str,
                  bundle: dict, confirmed: int) -> None:
    db.execute('''INSERT INTO reading_drafts (book_id, edition_id, switch_id, bundle_json, confirmed)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(book_id, edition_id) DO UPDATE SET
            switch_id = excluded.switch_id,
            bundle_json = excluded.bundle_json,
            confirmed = excluded.confirmed''',
        (book_id, edition_id, switch_id, json.dumps(bundle, ensure_ascii=False), confirmed))


def _load_draft(db: Connection, book_id: str, edition_id: str) -> Draft | None:
    row = db.execute('''SELECT bundle_json FROM reading_drafts
        WHERE book_id = ? AND edition_id = ?''', (book_id, edition_id)).fetchone()
    if row is None:
        return None
    return draft_from_bundle(json.loads(row[0]))


def _store_card(db: Connection, params: dict, response: dict) -> None:
    db.execute('''INSERT INTO reading_cards (card_id, book_id, params_json, response_json, created_at_ms)
        VALUES (?, ?, ?, ?, ?)''',
        (params['card_id'], params['book_id'],
         json.dumps(params, ensure_ascii=False, sort_keys=True),
         json.dumps(response, ensure_ascii=False), _now_ms()))


def _stored_card(db: Connection, card_id: str) -> tuple[dict, dict] | None:
    row = db.execute('''SELECT params_json, response_json FROM reading_cards
        WHERE card_id = ?''', (card_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row[0]), json.loads(row[1])


def _push_handoff(station: StationConfig, book_id: str, switch_id: str,
                  proof_id: str, edition_id: str, bundle: dict) -> bool:
    if not station.peer_url:
        # A desk without a peer is the standalone authority for its book.
        return True
    payload = {
        'book_id': book_id,
        'switch_id': switch_id,
        'proof_id': proof_id,
        'edition_id': edition_id,
        'status': 'effective',
        'draft': bundle,
    }
    status, _ = post_json(station.peer_url, HANDOFF_PATH, payload)
    return status == 200


def _verify_switch_with_peer(db: Connection, station: StationConfig,
                             state: tuple) -> Draft | None:
    """Verify a pending switch against the peer authority (核回).

    Returns the confirmed formal draft and upgrades local state when the peer
    answers with the same effective official edition.  Any transport failure
    or ambiguous answer leaves the local pending state untouched.
    """
    _book_id, _initial, switch_id, status, formal_edition_id = state
    if not station.peer_url or not switch_id or status != 'pending':
        return None
    path = '/reading-switches/' + quote(switch_id, safe='')
    http_status, body = get_json(station.peer_url, path)
    if http_status != 200 or not isinstance(body, dict):
        return None
    if body.get('status') != 'effective' or body.get('edition_id') != formal_edition_id:
        return None
    db.execute("UPDATE reading_book_states SET status = 'effective' WHERE book_id = ?",
               (_book_id,))
    db.execute("UPDATE reading_switch_records SET status = 'effective', updated_at_ms = ? "
               "WHERE switch_id = ?", (_now_ms(), switch_id))
    db.execute('''UPDATE reading_drafts SET confirmed = 1
        WHERE book_id = ? AND edition_id = ?''', (_book_id, formal_edition_id))
    return _load_draft(db, _book_id, formal_edition_id)


# ---------------------------------------------------------------------------
# Public: switch acceptance and read-only query
# ---------------------------------------------------------------------------

def _effective_body(switch_id: str, edition_id: str) -> dict:
    return {'switch_id': switch_id, 'status': 'effective', 'edition_id': edition_id}


def _pending_body(switch_id: str) -> dict:
    return {'switch_id': switch_id, 'status': 'pending'}


def _complete_or_resume(db: Connection, station: StationConfig,
                        row: tuple) -> tuple[int, dict]:
    switch_id, book_id, proof_id, params_json, status, edition_id, bundle_json = row
    bundle = json.loads(bundle_json) if bundle_json else None

    if status == 'effective' and bundle is not None:
        # Durable authoritative result: re-delivery is best effort; the stored
        # result is always returned as the idempotent re-fetch answer.
        if station.peer_url and bundle is not None:
            _push_handoff(station, book_id, switch_id, proof_id, edition_id, bundle)
        return 200, _effective_body(switch_id, edition_id)

    if bundle is None:
        raise RuntimeError('pending switch has no draft bundle')
    acknowledged = _push_handoff(station, book_id, switch_id, proof_id,
                                 edition_id, bundle)
    now = _now_ms()
    if acknowledged:
        db.execute('''UPDATE reading_switch_records
            SET status = 'effective', updated_at_ms = ? WHERE switch_id = ?''',
                    (now, switch_id))
        _upsert_book_state(db, book_id, station.initial_edition_id, switch_id,
                           'effective', edition_id)
        _upsert_draft(db, book_id, edition_id, switch_id, bundle, confirmed=1)
        return 200, _effective_body(switch_id, edition_id)
    db.execute('UPDATE reading_switch_records SET updated_at_ms = ? WHERE switch_id = ?',
               (now, switch_id))
    return 202, _pending_body(switch_id)


def post_reading_switch(db: Connection, station: StationConfig,
                         body: dict) -> tuple[int, dict]:
    book_id = require_id(body, 'book_id')
    switch_id = require_id(body, 'switch_id')
    proof_id = require_id(body, 'proof_id')
    params = {'book_id': book_id, 'switch_id': switch_id, 'proof_id': proof_id}

    existing = _switch_row(db, switch_id)
    if existing is not None:
        stored_params = json.loads(existing[3])
        if (stored_params.get('book_id') != book_id
                or stored_params.get('proof_id') != proof_id):
            raise ReadingConflict(
                f'switch {switch_id} already identifies different parameters')
        return _complete_or_resume(db, station, existing)

    sibling = db.execute('''SELECT switch_id FROM reading_switch_records
        WHERE book_id = ? AND switch_id <> ? LIMIT 1''', (book_id, switch_id)).fetchone()
    if sibling is not None:
        raise ReadingConflict(
            f'book {book_id} already has switch {sibling[0]}; another switch id is not allowed')

    proof = get_proof(db, proof_id)
    if proof is None:
        raise KeyError(f'unknown proof {proof_id}')
    base_edition = get_edition(db, station.initial_edition_id)
    if base_edition is None:
        raise KeyError(f'unknown starting edition {station.initial_edition_id}')
    if proof.recording_id != base_edition.recording_id or proof.window != base_edition.window:
        raise ValueError('switch proof must share the starting edition recording and window')

    edition_id = next_formal_edition_id(station.initial_edition_id)
    bundle = build_bundle(edition_id, proof)
    now = _now_ms()
    db.execute('''INSERT INTO reading_switch_records
        (switch_id, book_id, proof_id, params_json, status, edition_id, bundle_json,
         created_at_ms, updated_at_ms)
        VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)''',
        (switch_id, book_id, proof_id, json.dumps(params, ensure_ascii=False, sort_keys=True),
         edition_id, json.dumps(bundle, ensure_ascii=False), now, now))
    _upsert_book_state(db, book_id, station.initial_edition_id, switch_id,
                       'pending', edition_id)
    _upsert_draft(db, book_id, edition_id, switch_id, bundle, confirmed=0)

    row = _switch_row(db, switch_id)
    return _complete_or_resume(db, station, row)


def get_reading_switch(db: Connection, switch_id: str) -> tuple[int, dict]:
    row = _switch_row(db, switch_id)
    if row is None:
        raise KeyError(f'unknown switch {switch_id}')
    status = row[4]
    if status == 'effective':
        return 200, _effective_body(switch_id, row[5])
    return 202, _pending_body(switch_id)


# ---------------------------------------------------------------------------
# Internal HTTP handoff entry (peer desk -> this desk)
# ---------------------------------------------------------------------------

def post_handoff(db: Connection, station: StationConfig, body: dict) -> tuple[int, dict]:
    book_id = require_id(body, 'book_id')
    switch_id = require_id(body, 'switch_id')
    proof_id = require_id(body, 'proof_id')
    edition_id = require_id(body, 'edition_id')
    bundle = draft_from_bundle(body.get('draft') if isinstance(body.get('draft'), dict) else {})
    if bundle.edition_id != edition_id:
        raise ValueError('handoff edition_id does not match the draft bundle')

    params = {'book_id': book_id, 'switch_id': switch_id, 'proof_id': proof_id}
    existing = _switch_row(db, switch_id)
    if existing is not None:
        stored_params = json.loads(existing[3])
        if (stored_params.get('book_id') != book_id
                or stored_params.get('proof_id') != proof_id):
            raise ReadingConflict(
                f'switch {switch_id} already identifies different parameters')
    else:
        sibling = db.execute('''SELECT switch_id FROM reading_switch_records
            WHERE book_id = ? AND switch_id <> ? LIMIT 1''',
            (book_id, switch_id)).fetchone()
        if sibling is not None:
            raise ReadingConflict(
                f'book {book_id} already has switch {sibling[0]}; another switch id is not allowed')
        now = _now_ms()
        bundle_json = json.dumps(_bundle_dict(bundle), ensure_ascii=False)
        db.execute('''INSERT INTO reading_switch_records
            (switch_id, book_id, proof_id, params_json, status, edition_id, bundle_json,
             created_at_ms, updated_at_ms)
            VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)''',
            (switch_id, book_id, proof_id,
             json.dumps(params, ensure_ascii=False, sort_keys=True),
             edition_id, bundle_json, now, now))

    # The receiving desk keeps the delivered draft as an unconfirmed candidate
    # until it verifies the switch record with the authority (核回).
    _upsert_draft(db, book_id, edition_id, switch_id, _bundle_dict(bundle), confirmed=0)
    _upsert_book_state(db, book_id, station.initial_edition_id, switch_id,
                       'pending', edition_id)
    return 200, {'ok': True, 'switch_id': switch_id, 'status': 'pending',
                'edition_id': edition_id}


def _bundle_dict(draft: Draft) -> dict:
    return {
        'edition_id': draft.edition_id,
        'manuscript_id': draft.manuscript_id,
        'recording_id': draft.recording_id,
        'start_ms': draft.window.start_ms,
        'end_ms': draft.window.end_ms,
        'segments': [
            {
                'start_ms': item.window.start_ms,
                'end_ms': item.window.end_ms,
                'text': item.text,
                'citation': {
                    'transcript_id': item.citation.transcript_id,
                    'recording_id': item.citation.recording_id,
                    'contribution_id': item.citation.contribution_id,
                    'start_ms': item.citation.window.start_ms,
                    'end_ms': item.citation.window.end_ms,
                },
            }
            for item in draft.segments
        ],
    }


# ---------------------------------------------------------------------------
# Public: reading cards
# ---------------------------------------------------------------------------

def post_reading_card(db: Connection, station: StationConfig,
                       body: dict) -> tuple[int, dict]:
    book_id = require_id(body, 'book_id')
    card_id = require_id(body, 'card_id')
    window = parse_card_window(body)
    params = {
        'book_id': book_id,
        'card_id': card_id,
        'start_ms': window.start_ms if window is not None else None,
        'end_ms': window.end_ms if window is not None else None,
    }

    stored = _stored_card(db, card_id)
    if stored is not None:
        stored_params, stored_response = stored
        if stored_params != params:
            raise ReadingConflict(f'card {card_id} already identifies different parameters')
        return 200, stored_response

    state = _book_state(db, book_id)

    formal_draft: Draft | None = None
    if state is not None and state[3] == 'effective' and state[4]:
        formal_draft = _load_draft(db, book_id, state[4])
    if formal_draft is None and state is not None and state[3] == 'pending':
        confirmed = _verify_switch_with_peer(db, station, state)
        if confirmed is not None:
            formal_draft = confirmed
            state = _book_state(db, book_id)

    if formal_draft is not None:
        selected = select_segments(formal_draft.segments, window)
        response = render_card(book_id, card_id, 'edition', formal_draft.edition_id, selected)
        _store_card(db, params, response)
        return 200, response

    base_edition = get_edition(db, station.initial_edition_id)
    if base_edition is None:
        raise KeyError(f'unknown starting edition {station.initial_edition_id}')
    base_draft = draft_from_edition(base_edition)

    candidate: Draft | None = None
    if state is not None and state[4]:
        candidate = _load_draft(db, book_id, state[4])

    if candidate is None:
        # No switch has reached this desk: the fixed starting draft is current.
        selected = select_segments(base_draft.segments, window)
        response = render_card(book_id, card_id, 'edition', base_draft.edition_id, selected)
        _store_card(db, params, response)
        return 200, response

    base_selected = select_segments(base_draft.segments, window)
    candidate_selected = select_segments(candidate.segments, window)
    if tuple(segment_key(item) for item in base_selected) == \
            tuple(segment_key(item) for item in candidate_selected):
        response = render_card(book_id, card_id, 'agreement', None, candidate_selected)
        _store_card(db, params, response)
        return 200, response

    return 202, {'book_id': book_id, 'card_id': card_id, 'status': 'pending'}
