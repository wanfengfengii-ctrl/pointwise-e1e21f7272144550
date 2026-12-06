"""Compatibility facade for the reading-book switch feature.

The implementation lives in :mod:`reading.bookstore` (state, comparison and
card issuance) and :mod:`reading.handoff` (loopback HTTP transport).  This
module re-exports the public entry points so callers can import the feature
under the ``reading.switches`` name as well.
"""

from reading.bookstore import (
    ReadingConflict,
    create_reading_schema,
    get_reading_switch,
    post_handoff,
    post_reading_card,
    post_reading_switch,
)
from reading.handoff import HANDOFF_PATH, get_json, post_json
from reading.station import StationConfig

__all__ = [
    'ReadingConflict',
    'StationConfig',
    'HANDOFF_PATH',
    'create_reading_schema',
    'get_reading_switch',
    'post_handoff',
    'post_reading_card',
    'post_reading_switch',
    'get_json',
    'post_json',
]
