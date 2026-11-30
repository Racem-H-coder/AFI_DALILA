"""Offline lexical evidence; dictionary matches never rewrite text or confirm slots."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

from backend.services.derja import is_protected_code

PATH=Path(__file__).resolve().parents[1]/'resources/tunisian_lexicon.json'
_WORDS=re.compile(r'[\w\u064b-\u065f\u0670\u0640]+',re.UNICODE)
_AR_MARKS=re.compile('[\u064b-\u065f\u0670\u0640]')


def _key(text):
    text=_AR_MARKS.sub('',unicodedata.normalize('NFKC',text).casefold())
    text=text.translate(str.maketrans({'أ':'ا','إ':'ا','آ':'ا','ى':'ي','ة':'ه'}))
    if re.search('[a-z]',text):
        text=re.sub(r'([a-z])\1{2,}',r'\1',text)
        for raw,normal in (('kh','5'),('ch','sh'),('ouw','u'),('ou','u'),('oo','u'),('iy','i'),('7','h')):text=text.replace(raw,normal)
    return text


@lru_cache(maxsize=1)
def _index():
    data=json.loads(PATH.read_text(encoding='utf-8'))
    result={}
    skeletons={}
    for entry in data['entries']:
        keys={_key(alias) for alias in entry['aliases']}
        for key in keys:
            result.setdefault(key,[]).append(entry)
        for skeleton in {_skeleton(key) for key in keys if re.fullmatch('[a-z235789 ]+',key)}:
            if len(skeleton)>=3:skeletons.setdefault(skeleton,[]).append(entry)
    return data,result,skeletons


def _skeleton(text):
    return re.sub('[aeiou ]','',_key(text))


def lexical_hints(text: str,limit: int=12)->list[dict]:
    """Return exact normalized span matches with all senses; never fuzzy-guess critical tokens."""
    _,index,skeletons=_index()
    tokens=list(_WORDS.finditer(text or ''))
    found=[]
    occupied=set()
    for start,token in enumerate(tokens):
        if start in occupied or is_protected_code(token.group()) or token.group().isdigit():continue
        for size in range(min(5,len(tokens)-start),0,-1):
            group=tokens[start:start+size]
            if any(is_protected_code(part.group()) or part.group().isdigit() for part in group):continue
            raw=(text or '')[group[0].start():group[-1].end()]
            rows=index.get(_key(raw),[])
            phonetic=False
            if not rows and size==1 and re.fullmatch('[a-zA-Z235789]{3,24}',raw):
                rows=skeletons.get(_skeleton(raw),[])
                phonetic=bool(rows)
            if not rows:continue
            seen=set()
            for row in rows:
                if row['concept_id'] in seen:continue
                seen.add(row['concept_id'])
                found.append({'matched':raw,'span':[group[0].start(),group[-1].end()],
                              'concept_id':row['concept_id'],'category':row['category'],
                              'glosses':row.get('glosses',{}),'source_ids':row['source_ids'],
                              'source_entry_url':row.get('source_entry_url'),
                              'semantic_verified':bool(row.get('semantic_verified')) and not phonetic,
                              'confidence':'phonetic_candidate' if phonetic else 'lexical_candidate',
                              'ambiguous':phonetic or len(rows)>1 or len(row.get('glosses',{}).get('en',[]))>1})
            occupied.update(range(start,start+size))
            break
        if len(found)>=limit:break
    return found[:limit]


def lexicon_stats():
    data,index,_=_index()
    return {'entries':len(data['entries']),'normalized_aliases':len(index),'sources':list(data['sources']),'network_required':False}
