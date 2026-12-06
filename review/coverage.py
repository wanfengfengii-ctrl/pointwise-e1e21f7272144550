from collections.abc import Iterable

from contributions.intervals import Window


class CoverageError(ValueError):
    def __init__(self, kind: str, start_ms: int, end_ms: int):
        super().__init__(f'{kind} [{start_ms},{end_ms})')


def check_coverage(target: Window, segments: Iterable[Window]) -> None:
    cursor = target.start_ms
    for span in sorted(segments, key=lambda w: (w.start_ms, w.end_ms)):
        if span.start_ms > cursor:
            raise CoverageError('gap', cursor, span.start_ms)
        if span.start_ms < cursor:
            raise CoverageError('overlap', span.start_ms, min(cursor, span.end_ms))
        cursor = span.end_ms
    if cursor < target.end_ms:
        raise CoverageError('gap', cursor, target.end_ms)
    if cursor > target.end_ms:
        raise CoverageError('overrun', target.end_ms, cursor)
