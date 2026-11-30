"""Offline dictionary evidence, spelling tolerance, and protected-token boundaries."""
import pytest
import re
from lxml import etree
from backend.db.import_derja_ninja import parse_entry
from backend.services.tunisian_lexicon import lexical_hints,lexicon_stats


def english(hints):
    return {meaning for hint in hints for meaning in hint['glosses'].get('en',[])}


def test_dictionary_is_substantial_and_offline():
    stats=lexicon_stats()
    assert stats['entries']>=500 and stats['normalized_aliases']>=1000
    assert not stats['network_required']


@pytest.mark.parametrize('word',['hanout','7anout','حانوت','حَانُوتْ'])
def test_shop_word_has_grounded_dictionary_evidence(word):
    hints=lexical_hints(word)
    assert any(re.search(r'\b(?:shop|store)\b',meaning,re.I) for meaning in english(hints))
    assert all(hint['semantic_verified'] for hint in hints)
    assert all('derja_ninja' in hint['source_ids'] for hint in hints)
    assert all(hint['matched']==word for hint in hints)


def test_phonetic_backoff_is_a_candidate_never_silent_rewriting():
    raw='hnout'
    hints=lexical_hints(raw)
    assert any(re.search(r'\b(?:shop|store)\b',meaning,re.I) for meaning in english(hints))
    assert all(hint['ambiguous'] and hint['confidence']=='phonetic_candidate' for hint in hints)
    assert not any(hint['semantic_verified'] for hint in hints)
    assert all(hint['matched']==raw for hint in hints)


def test_numbers_codes_and_phases_never_become_word_corrections():
    assert lexical_hints('ISO9001 B2B 3D 2000 500000 DT GP1 A1 III')==[]


def test_unknown_word_is_not_forced_into_dictionary_meaning():
    assert lexical_hints('zzqxxvzzqxx')==[]


def test_importer_reads_actual_definition_not_a_matching_example():
    card=etree.HTML('''<li class="search-result"><div class="search-result__definition_in_english"><a href="/e/abc"></a>cart</div><div class="search-result__term_in_arabic">شاريو<span class="transliterate-text">chariot</span></div><div class="example-sentence">I put groceries in the cart.</div></li>''').find('.//li')
    entry=parse_entry(card)
    assert entry['glosses']=={'en':['cart']}
    assert entry['source_entry_url']=='https://derja.ninja/e/abc'
    assert all('groceries' not in alias for alias in entry['aliases'])
