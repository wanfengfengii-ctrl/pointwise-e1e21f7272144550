from sqlite3 import Connection

from publication.assemble import assemble_passages
from publication.current import set_current_edition_id
from publication.editions import save_edition
from publication.requests import ReleaseReceipt, find_release_replay, store_release_receipt
from review.proofs import resolve_publishable_proof


def release_edition(db: Connection, request_id: str, proof_id: str) -> ReleaseReceipt:
    """Release within the caller's write transaction."""
    replay = find_release_replay(db, request_id, proof_id)
    if replay is not None:
        return replay
    proof = resolve_publishable_proof(db, proof_id)
    edition = save_edition(db, proof, assemble_passages(proof))
    receipt = ReleaseReceipt(request_id, proof_id, edition.number)
    store_release_receipt(db, receipt)
    set_current_edition_id(db, edition.number)
    return receipt
