from dataclasses import dataclass
from sqlite3 import Connection

from contributions.intervals import Window
from contributions.recordings import Recording, get_recording
from contributions.transcripts import Transcript, get_transcript


@dataclass(frozen=True)
class SourceCitation:
    transcript_id: str
    recording_id: str
    contribution_id: str
    window: Window


def require_recording(db: Connection, recording_id: str) -> Recording:
    recording = get_recording(db, recording_id)
    if recording is None:
        raise KeyError(f'unknown recording {recording_id}')
    return recording


def require_transcript(db: Connection, transcript_id: str) -> Transcript:
    transcript = get_transcript(db, transcript_id)
    if transcript is None:
        raise KeyError(f'unknown transcript {transcript_id}')
    return transcript


def cite_transcript(transcript: Transcript) -> SourceCitation:
    return SourceCitation(transcript.transcript_id, transcript.recording_id,
                          transcript.contribution_id, transcript.window)
