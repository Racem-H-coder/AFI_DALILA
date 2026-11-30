"""Build an attributed offline lexicon from primary Derja.Ninja text entries.

English search queries are discovery inputs, NEVER translation labels. Only each
entry's actual definition is imported. Audio, example sentences and scripts are excluded.
"""
from __future__ import annotations

import hashlib
import argparse
import json
from pathlib import Path
import re
import time

import httpx
from lxml import etree

ROOT=Path(__file__).resolve().parents[2]
TARGET=ROOT/'backend/resources/tunisian_lexicon.json'
MARKS=re.compile('[\u064b-\u065f\u0670\u0640]')
NSOURCE='https://derja.ninja'


def parse_entry(card):
    """Read word/definition siblings from one primary result, not its example text."""
    english=card.xpath('.//*[contains(concat(" ",normalize-space(@class)," ")," search-result__definition_in_english ")]')
    arabic=card.xpath('.//*[contains(concat(" ",normalize-space(@class)," ")," search-result__term_in_arabic ")]')
    if not english or not arabic:return None
    links=english[0].xpath('.//a[starts-with(@href,"/e/")]/@href')
    if not links:return None
    definition=re.sub(r'\s+',' ',''.join(english[0].itertext())).strip()
    # Only direct text nodes contain the word; nested scripts/audio/examples are not vocabulary.
    word=re.sub(r'\s+',' ',''.join(arabic[0].xpath('./text()'))).strip()
    translits=arabic[0].xpath('.//*[contains(concat(" ",normalize-space(@class)," ")," transliterate-text ")]/text()')
    if not word or not definition or len(word)>180 or len(definition)>900:return None
    return {'concept_id':'derja_ninja:'+links[0].split('/')[-1], 'category':'lexical',
            'canonical_activity':None,'aliases':sorted({word,MARKS.sub('',word),*[value.strip() for value in translits if value.strip()]}),
            'glosses':{'en':[definition]},'source_ids':['derja_ninja'],
            'source_entry_url':NSOURCE+links[0], 'semantic_verified':True,
            'note':'Primary dictionary definition; polysemy still needs conversational context. Not a business eligibility decision.'}


BUSINESS_QUERIES=('shop','store','work','manufacture','factory','industrial','build','sell','buy','food','sandwich','restaurant','bread','flour','bakery','sew','clothes','textile','fabric','wool','leather','wood','furniture','metal','iron','steel','machine','repair','car','parts','plastic','rubber','chemical','package','bottle','paper','cardboard','glass','cement','stone','marble','oil','olive','milk','cheese','warehouse','storage','transport','truck','export','import','budget','money','land','rent','electric','water','gas','safety','waste','recycle','solar','wire','cable','produce','make','open','business','trade','farmer','fish','fruit')
BUSINESS_QUERIES+=('soap','detergent','carpentry','carpenter','welding','electronics','appliance','spice','garment','construction','tailor','packaging','carwash','laundry','hairdresser','grocery','retail','wholesale','equipment','aluminium','carpet','ceramic','machinery')


def collect(queries=BUSINESS_QUERIES):
    rows={}
    snapshots=[]
    with httpx.Client(timeout=60,follow_redirects=True,headers={'User-Agent':'Dalila-Dictionary-Research/1.0'}) as client:
        for query in queries:
            parser=etree.HTMLPullParser(events=('end',),tag='li',no_network=True)
            digest=hashlib.sha256()
            size=0
            with client.stream('GET',NSOURCE+'/search',params={'search':query,'script':'english'}) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes(65536):
                    size+=len(chunk)
                    if size>120*1024*1024:raise ValueError('Dictionary discovery response exceeded the bounded import size')
                    digest.update(chunk)
                    parser.feed(chunk)
                    for _,card in parser.read_events():
                        if 'search-result' in card.get('class','').split():
                            entry=parse_entry(card)
                            if entry:rows[entry['concept_id']]=entry
                        parent=card.getparent()
                        if parent is not None:parent.remove(card)
                snapshots.append({'url':str(response.url),'sha256':digest.hexdigest(),'bytes':size})
            if len(snapshots)%10==0:
                print(json.dumps({'queries_done':len(snapshots),'primary_entries':len(rows)}),flush=True)
            time.sleep(.3)
    return rows,snapshots


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--extend',action='store_true',help='Retain verified entries and collect only new discovery queries')
    args=parser.parse_args()
    existing=json.loads(TARGET.read_text(encoding='utf-8')) if args.extend and TARGET.exists() else {}
    snapshots=existing.get('sources',{}).get('derja_ninja',{}).get('snapshots',[])
    from urllib.parse import urlparse,parse_qs
    done={parse_qs(urlparse(item['url']).query).get('search',[''])[0] for item in snapshots}
    new_rows,new_snapshots=collect([query for query in BUSINESS_QUERIES if query not in done])
    rows={entry['concept_id']:entry for entry in existing.get('entries',[]) if entry.get('semantic_verified')}
    rows.update(new_rows)
    snapshots+=new_snapshots
    # Snapshot results are reproducible inputs to future reviews; application requests never fetch the web.
    data={'schema_version':1,'license':'CC-BY-SA-4.0','sources':{'derja_ninja':{
        'title':'Derja.Ninja primary text dictionary','url':NSOURCE+'/',
        'license':'CC-BY-SA-4.0','license_url':NSOURCE+'/about/',
        'attribution':'Derja.Ninja','changes':'Extracted actual headwords, generated site transliterations and definition text; discarded audio, examples and markup.',
        'snapshots':snapshots}},'entries':sorted(rows.values(),key=lambda entry:entry['concept_id'])}
    if len(rows)<500:raise ValueError('Unexpectedly small primary dictionary snapshot; previous output left intact')
    TARGET.parent.mkdir(exist_ok=True)
    temp=TARGET.with_suffix('.json.pending')
    temp.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    temp.replace(TARGET)
    print(json.dumps({'entries':len(rows),'aliases':sum(len(entry['aliases']) for entry in rows.values()),'bytes':TARGET.stat().st_size}),flush=True)


if __name__=='__main__':main()
