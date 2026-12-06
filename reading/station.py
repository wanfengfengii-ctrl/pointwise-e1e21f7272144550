"""Per-desk startup configuration for the reading-book switch flow.

The museum affairs desk (馆务台) and the touring reading desk (巡展读台) run
the same archive service against independent SQLite files.  Each process is
told which reading book it serves, which fixed starting draft it holds and
where the peer desk listens on loopback.  Configuration comes from the
documented ``READING_*`` environment variables; in-process harnesses may pass
an explicit :class:`StationConfig` to :func:`reading.server.make_server`.
"""

from dataclasses import dataclass
import os


DEFAULT_BOOK_ID = 'B1'
DEFAULT_INITIAL_EDITION_ID = 'E1'


@dataclass(frozen=True)
class StationConfig:
    book_id: str = DEFAULT_BOOK_ID
    initial_edition_id: str = DEFAULT_INITIAL_EDITION_ID
    peer_url: str | None = None

    @classmethod
    def from_env(cls) -> 'StationConfig':
        peer = os.environ.get('READING_PEER_URL')
        return cls(
            book_id=os.environ.get('READING_BOOK_ID') or DEFAULT_BOOK_ID,
            initial_edition_id=(os.environ.get('READING_INITIAL_EDITION_ID')
                                or DEFAULT_INITIAL_EDITION_ID),
            peer_url=peer.strip() if peer and peer.strip() else None,
        )

    def with_peer(self, peer_url: str | None) -> 'StationConfig':
        return StationConfig(self.book_id, self.initial_edition_id, peer_url)
