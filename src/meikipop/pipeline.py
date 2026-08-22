from dataclasses import dataclass


@dataclass(frozen=True)
class LookupTarget:
    paragraph_text: str
    character_index: int
    lookup_text: str


@dataclass(frozen=True)
class ResolvedLookup:
    target: LookupTarget
    entries: tuple[object, ...]
