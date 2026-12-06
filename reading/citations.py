from contributions.lookup import SourceCitation


def render_citation(citation: SourceCitation) -> dict:
    return {
        'transcript_id': citation.transcript_id,
        'recording_id': citation.recording_id,
        'contribution_id': citation.contribution_id,
        'start_ms': citation.window.start_ms,
        'end_ms': citation.window.end_ms,
    }
