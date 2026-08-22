from meikipop.dictionary.lookup import DictionaryEntry
from meikipop.pipeline import LookupTarget, ResolvedLookup


def resolved_lookup(
    looked_up_text='食べました。',
    paragraph_text='昨日、食べました。',
    dictionary_form='食べる',
    reading='たべる',
    match_length=5,
):
    target = LookupTarget(paragraph_text, 3, looked_up_text)
    entry = DictionaryEntry(
        id=1,
        written_form=dictionary_form,
        reading=reading,
        senses=[],
        freq=100,
        deconjugation_process=('past',),
        match_length=match_length,
    )
    return ResolvedLookup(target, (entry,))
