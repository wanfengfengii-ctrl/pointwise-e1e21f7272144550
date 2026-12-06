from sqlite3 import Connection

from contributions.lookup import SourceCitation, cite_transcript, require_transcript
from review.queue import ReviewPacket


class ProvenanceError(ValueError):
    pass


def verify_provenance(db: Connection, packet: ReviewPacket) -> tuple[SourceCitation, ...]:
    citations = []
    for item in packet.texts:
        transcript = require_transcript(db, item.transcript_id)
        if transcript.recording_id != packet.manuscript.recording_id:
            raise ProvenanceError(
                f'transcript {transcript.transcript_id} belongs to recording {transcript.recording_id}, '
                f'expected {packet.manuscript.recording_id} for segment '
                f'[{item.window.start_ms},{item.window.end_ms})'
            )
        citations.append(cite_transcript(transcript))
    return tuple(citations)
