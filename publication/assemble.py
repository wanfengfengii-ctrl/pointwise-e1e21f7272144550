from dataclasses import dataclass

from contributions.intervals import Window
from contributions.lookup import SourceCitation
from review.proofs import Proof


@dataclass(frozen=True)
class PublishedPassage:
    position: int
    text_number: int
    passage_number: int
    window: Window
    text: str
    citation: SourceCitation


def assemble_passages(proof: Proof) -> tuple[PublishedPassage, ...]:
    ordered = sorted(proof.passages, key=lambda item: item.window.start_ms)
    return tuple(
        PublishedPassage(position, item.text_number, item.passage_number,
                         item.window, item.text, item.citation)
        for position, item in enumerate(ordered)
    )
