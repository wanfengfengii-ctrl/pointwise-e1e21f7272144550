from sqlite3 import Connection

from publication.editions import Edition
from reading.citations import render_citation
from reading.editions import read_current_edition, read_fixed_edition
from reading.windows import intersecting_passages, parse_read_window


def _render(edition: Edition, query: dict[str, list[str]]) -> dict:
    items = intersecting_passages(edition.passages, parse_read_window(query))
    segments = [{
        'position': item.position,
        'passage_id': f'G{item.passage_number}',
        'text_id': f'X{item.text_number}',
        'start_ms': item.window.start_ms,
        'end_ms': item.window.end_ms,
        'text': item.text,
        'citation': render_citation(item.citation),
    } for item in items]
    return {
        'edition_id': edition.edition_id,
        'proof_id': edition.proof_id,
        'manuscript_id': edition.manuscript_id,
        'recording_id': edition.recording_id,
        'start_ms': edition.window.start_ms,
        'end_ms': edition.window.end_ms,
        'segments': segments,
        'text': '\n'.join(item.text for item in items),
    }


def get_current_reading(db: Connection, query: dict[str, list[str]]) -> dict:
    return _render(read_current_edition(db), query)


def get_fixed_reading(db: Connection, edition_id: str, query: dict[str, list[str]]) -> dict:
    return _render(read_fixed_edition(db, edition_id), query)
