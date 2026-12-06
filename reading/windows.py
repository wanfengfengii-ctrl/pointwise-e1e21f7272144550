import re

from contributions.intervals import Window, make_window, overlaps
from publication.assemble import PublishedPassage


def parse_read_window(query: dict[str, list[str]]) -> Window | None:
    if not query:
        return None
    if query.keys() != {'start_ms', 'end_ms'}:
        raise ValueError('supply both start_ms and end_ms')
    values = []
    for field in ('start_ms', 'end_ms'):
        entries = query[field]
        if len(entries) != 1 or re.fullmatch(r'[0-9]+', entries[0]) is None:
            raise ValueError(f'{field} must be a single nonnegative integer')
        values.append(int(entries[0]))
    return make_window(*values)


def intersecting_passages(passages: tuple[PublishedPassage, ...],
                          window: Window | None) -> tuple[PublishedPassage, ...]:
    if window is None:
        return passages
    return tuple(item for item in passages if overlaps(item.window, window))
