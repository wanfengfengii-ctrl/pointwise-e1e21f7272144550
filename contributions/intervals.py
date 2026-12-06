from dataclasses import dataclass


@dataclass(frozen=True)
class Window:
    start_ms: int
    end_ms: int


def make_window(start_ms: object, end_ms: object) -> Window:
    if type(start_ms) is not int or type(end_ms) is not int:
        raise ValueError('start_ms and end_ms must be integers')
    if not 0 <= start_ms < end_ms:
        raise ValueError('a window requires 0 <= start_ms < end_ms')
    return Window(start_ms, end_ms)


def contains_window(outer: Window, inner: Window) -> bool:
    return outer.start_ms <= inner.start_ms and inner.end_ms <= outer.end_ms


def overlaps(left: Window, right: Window) -> bool:
    return left.start_ms < right.end_ms and right.start_ms < left.end_ms
