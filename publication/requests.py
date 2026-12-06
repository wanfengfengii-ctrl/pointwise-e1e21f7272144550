from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class ReleaseReceipt:
    request_id: str
    proof_id: str
    edition_number: int

    @property
    def edition_id(self) -> str:
        return f'E{self.edition_number}'


class ReleaseConflict(Exception):
    pass


def create_release_request_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS release_requests (
        request_id TEXT PRIMARY KEY NOT NULL,
        proof_id TEXT NOT NULL,
        edition_number INTEGER NOT NULL UNIQUE REFERENCES editions(number)
    )''')


def find_release_replay(db: Connection, request_id: str, proof_id: str) -> ReleaseReceipt | None:
    row = db.execute('SELECT proof_id, edition_number FROM release_requests WHERE request_id = ?',
                     (request_id,)).fetchone()
    if row is None:
        return None
    original_proof, edition_number = row
    if original_proof != proof_id:
        raise ReleaseConflict('request_id already identifies a different proof')
    return ReleaseReceipt(request_id, original_proof, edition_number)


def store_release_receipt(db: Connection, receipt: ReleaseReceipt) -> None:
    db.execute('INSERT INTO release_requests VALUES (?, ?, ?)',
               (receipt.request_id, receipt.proof_id, receipt.edition_number))
