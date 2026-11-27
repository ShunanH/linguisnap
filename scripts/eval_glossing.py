#!/usr/bin/env python3
"""LinguiSnap sentence-only zero-shot glossing audit on SIGMORPHON 2023 data_v2.
Run in LinguiSnap repo root after downloading the upstream repository separately.
No external data is bundled. Noncommercial research only; inspect license/API terms.
Uses the existing analyze fast path and original en-all prompt, not a new gloss prompt.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import statistics
import subprocess
import sys
import tempfile
import unicodedata as ud

ROOT = Path(__file__).resolve().parents[1]
# Also support downloading directly into the root instead of scripts/.
if not (ROOT / 'services/api').exists():
    ROOT = Path(__file__).resolve().parent
LANGS = {'Tsez': 'ddo', 'Gitksan': 'git', 'Lezgi': 'lez'}
VERSION = '1.0'
EDGE = '.,;:!?…«»“”„()[]{}<>\"¿¡'
SPLIT = re.compile(r'[-=~]')


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def nfc(s):
    return ud.normalize('NFC', s)


def token(s):
    # Keep meaningful apostrophes/glottal stops and internal punctuation.
    return nfc(s).casefold().strip(EDGE)


def wordlike(s):
    return any(c.isalnum() for c in s)


def parse_data(content):
    """Read blank-line separated IGT records; reject duplicate tiers."""
    for i, block in enumerate(re.split(r'\n\s*\n', content.strip()), 1):
        tiers = {}
        for line in block.splitlines():
            m = re.match(r'^\\([tmglp])(?:\s+(.*))?$', line.strip())
            if m:
                k, v = m.group(1), m.group(2) or ''
                if k in tiers:
                    raise ValueError(f'duplicate tier {k} in block {i}')
                tiers[k] = v.strip()
        yield i, tiers


def eligible(tiers):
    if not all(tiers.get(k) for k in ('t', 'm', 'g')):
        return None, 'missing tier'
    if len(tiers['t']) > 1200:
        return None, 'source exceeds AgentRequest limit'
    t, m, g = (tiers[k].split() for k in ('t', 'm', 'g'))
    if not len(t) == len(m) == len(g):
        return None, 'source/morph/gloss word counts differ'
    words = [{'surface': a, 'segmentation': b, 'gloss': c}
             for a, b, c in zip(t, m, g) if wordlike(token(a))]
    if not words:
        return None, 'no lexical tokens'
    return words, None


def prepare(dataset, per_language, seed):
    meta = {'dataset': 'SIGMORPHON 2023 Interlinear Glossing', 'version': 'data_v2',
            'repository': 'https://github.com/sigmorphon/2023glossingST',
            'commit': subprocess.check_output(['git', '-C', str(dataset), 'rev-parse', 'HEAD'], text=True).strip(),
            'seed': seed, 'per_language': per_language, 'scorer_version': VERSION,
            'condition': 'sentence-only zero-shot; original en-all prompt; deepseek-flash; analyze fast path',
            'languages': {}}
    cases = []
    for lang, code in LANGS.items():
        directory = dataset / 'data_v2' / lang
        file = directory / f'{code}-test-track2-uncovered'
        license_file = directory / 'LICENSE'
        license_raw = license_file.read_bytes()
        if 'Attribution-NonCommercial 4.0 International' not in license_raw.decode('utf-8-sig'):
            raise ValueError(f'Unexpected license for {lang}; review before use.')
        raw = file.read_bytes()
        candidates, exclusions, seen = [], Counter(), set()
        for index, tiers in parse_data(raw.decode('utf-8-sig')):
            gold, reason = eligible(tiers)
            if reason:
                exclusions[reason] += 1
                continue
            source = tiers['t']
            dedup_key = nfc(source).strip()
            if dedup_key in seen:
                exclusions['duplicate source'] += 1
                continue
            seen.add(dedup_key)
            casespec = {'id': f'{code}:{index}', 'language': lang, 'source': source, 'gold': gold}
            candidates.append(casespec)
        if len(candidates) < per_language:
            raise ValueError(f'{lang}: only {len(candidates)} eligible rows')
        random.Random(f'{seed}:{code}').shuffle(candidates)
        selected = candidates[:per_language]
        meta['languages'][lang] = {'file': str(file.relative_to(dataset)), 'sha256': sha(raw),
            'license': 'CC BY-NC 4.0', 'license_sha256': sha(license_raw),
            'eligible': len(candidates), 'excluded': dict(exclusions),
            'selected_ids': [r['id'] for r in selected]}
        cases.extend(selected)
    return cases, meta


def boundaries(parts, surface):
    """Offsets in normalized surface codepoints; None for non-concatenative cases."""
    pieces = [nfc(p).casefold().strip('-=~') for p in parts]
    if not pieces:
        return None
    pieces[0] = pieces[0].lstrip(EDGE)
    pieces[-1] = pieces[-1].rstrip(EDGE)
    if any(not p for p in pieces) or ''.join(pieces) != token(surface):
        return None
    offsets, pos = set(), 0
    for p in pieces[:-1]:
        pos += len(p)
        offsets.add(pos)
    return offsets


def gloss_units(gloss):
    return [x for x in SPLIT.split(nfc(gloss).strip()) if x]


def smallcaps(s):
    result = []
    for c in s:
        name = ud.name(c, '')
        if name.startswith('LATIN LETTER SMALL CAPITAL '):
            letter = name.removeprefix('LATIN LETTER SMALL CAPITAL ')
            result.append(letter if len(letter) == 1 else c)
        else:
            result.append(c)
    return ''.join(result)


def tags(gloss):
    # Heuristic: uppercase alphanumeric components, not a universal tag ontology.
    units = re.split(r'[-=~.:]', smallcaps(nfc(gloss)))
    return Counter(x for x in units if re.fullmatch(r'[A-Z0-9]+', x) and any(c.isalpha() for c in x))


def distance(a, b):
    prev = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[-1]+1, prev[j]+1, prev[j-1]+(x != y)))
        prev = row
    return prev[-1]


def score(gold, analysis):
    """Align by actual source tokens, never blindly zip model output to gold.
    Failed analyses score as missing predictions. Gold boundary F1 is restricted
    to gold words whose segmentation concatenates to their surface form.
    """
    pred = [w for w in (analysis or {}).get('words', []) if wordlike(token(w['original']))]
    a = [token(w['surface']) for w in gold]
    b = [token(w['original']) for w in pred]
    matches = {i+k:j+k for i,j,n in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() for k in range(n)}
    counts = Counter(gold_words=len(gold), predicted_words=len(pred), aligned_words=len(matches))
    for i, g in enumerate(gold):
        p = pred[matches[i]] if i in matches else None
        pg = p['gloss'] if p else ''
        counts['word_gloss_correct'] += int(p is not None and nfc(pg).strip() == nfc(g['gloss']).strip())
        gu, pu = gloss_units(g['gloss']), gloss_units(pg)
        counts['gold_gloss_units'] += len(gu)
        counts['gloss_unit_edits'] += distance(gu, pu)
        gt, pt = tags(g['gloss']), tags(pg)
        counts['tag_tp'] += sum((gt & pt).values())
        counts['tag_fn'] += sum((gt - pt).values())
        counts['tag_fp'] += sum((pt - gt).values())
        gb = boundaries(SPLIT.split(g['segmentation']), g['surface'])
        if gb is None:
            counts['gold_non_surface_words'] += 1
            continue
        counts['boundary_eligible_words'] += 1
        counts['gold_segmented_words'] += bool(gb)
        pb = boundaries([m['text'] for m in p['morphemes']], g['surface']) if p else None
        counts['prediction_surface_reconstructible'] += pb is not None
        counts['segmentation_exact_words'] += int(pb is not None and pb == gb)
        if gb:
            counts['segmented_exact_words'] += int(pb is not None and pb == gb)
        pb = pb if pb is not None else set()
        counts['boundary_tp'] += len(gb & pb)
        counts['boundary_fn'] += len(gb - pb)
        counts['boundary_fp'] += len(pb - gb)
    matched = set(matches.values())
    for j, p in enumerate(pred):
        if j not in matched:
            counts['gloss_unit_edits'] += len(gloss_units(p['gloss']))
            counts['tag_fp'] += sum(tags(p['gloss']).values())
    return dict(counts)


def ratio(a, b):
    return a / b if b else None


def prf(c, prefix):
    tp, fp, fn = (c[f'{prefix}_{k}'] for k in ('tp','fp','fn'))
    return {'precision': ratio(tp,tp+fp), 'recall': ratio(tp,tp+fn), 'f1': ratio(2*tp,2*tp+fp+fn)}


def summarize(rows):
    out = {}
    for lang in [*LANGS, 'ALL']:
        group = [r for r in rows if lang == 'ALL' or r['language'] == lang]
        if not group:
            continue
        c = Counter()
        for r in group:
            c.update(r['counts'])
        times = sorted(r['metrics']['latency_ms'] for r in group)
        out[lang] = {'n': len(group), 'valid_analyses': sum(r['valid_analysis'] for r in group),
            'schema_validity': ratio(sum(r['valid_analysis'] for r in group),len(group)),
            'source_token_alignment_precision': ratio(c['aligned_words'],c['predicted_words']),
            'source_token_alignment_recall': ratio(c['aligned_words'],c['gold_words']),
            'word_gloss_exact_accuracy': ratio(c['word_gloss_correct'],c['gold_words']),
            'gloss_unit_edit_error_rate': ratio(c['gloss_unit_edits'],c['gold_gloss_units']),
            'heuristic_grammatical_tag': prf(c,'tag'),
            'surface_boundary': prf(c,'boundary'),
            'boundary_gold_coverage': ratio(c['boundary_eligible_words'],c['gold_words']),
            'predicted_surface_reconstruction_rate': ratio(c['prediction_surface_reconstructible'],c['boundary_eligible_words']),
            'surface_segmentation_exact_accuracy': ratio(c['segmentation_exact_words'],c['boundary_eligible_words']),
            'surface_segmented_words_exact_accuracy': ratio(c['segmented_exact_words'],c['gold_segmented_words']),
            'p50_ms': statistics.median(times), 'p95_ms_nearest_rank': times[math.ceil(.95*len(times))-1],
            'mean_logical_model_calls': statistics.mean(r['metrics']['model_calls'] for r in group),
            'stop_reasons': dict(Counter(r['stop_reason'] for r in group)), 'counts': dict(c)}
    return out


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def self_test():
    text = '\\t cats ran .\n\\m cat-s run-PST .\n\\g cat-PL run-PST .\n\\l Cats ran.\n\n\\t test\n\\m test\n\\g test\n'
    parsed = list(parse_data(text))
    assert len(parsed)==2
    g, reason = eligible(parsed[0][1]); assert reason is None and len(g)==2
    def w(s, m, gloss):
        return {'original':s,'morphemes':[{'text':x} for x in m],'gloss':gloss}
    p = {'words':[w('cats',['cat','-s'],'cat-PL'),w('ran',['ran'],'run-PST')]}
    c=score(g,p)
    assert c['word_gloss_correct']==2 and c['boundary_tp']==1 and c['gold_non_surface_words']==1
    assert c['segmentation_exact_words']==1 and c['tag_tp']==2
    c=score(g,{'words':[w('extra',['extra'],'NEG'),w('ran',['ran'],'run-PRS')]})
    assert c['aligned_words']==1 and c['word_gloss_correct']==0 and c['boundary_fn']==1 and c['tag_fp']==2 and c['tag_fn']==2
    c=score(g,None); assert c['gold_words']==2 and c['tag_fn']==2 and c['boundary_fn']==1
    assert boundaries(['ca','ts'],'cats')=={2}
    assert boundaries(['cat','-s'],'Cats.')=={3}
    assert boundaries(['c','-at','-s'],'cats')=={1,3}
    assert boundaries(['run','-PST'],'ran') is None
    assert tags('run-PST.3SG')==Counter({'PST':1,'3SG':1})
    assert distance(['a','b'],['x','a','b'])==1
    assert eligible({'t':'a b','m':'a','g':'A B'})[1] is not None
    assert ratio(0,0) is None
    print('Self-test: PASS (parser, source alignment, missing/extra tokens, boundary eligibility, tag scoring, edit distance).')


async def live(args, cases, meta):
    key = os.getenv('DEEPSEEK_DEFAULT_KEY','').strip()
    if not key:
        raise SystemExit('DEEPSEEK_DEFAULT_KEY missing; load in this terminal.')
    sys.path.insert(0,str(ROOT/'services/api'))
    sys.path.insert(0,str(ROOT/'scripts'))
    from app.learning_agent import AgentRequest, Memory, run
    from app.agent_app import make_complete, MODEL
    from eval_assistant import prompt
    if MODEL != 'deepseek-flash':
        raise SystemExit(f'Unexpected model: {MODEL}')
    sys_prompt = prompt()
    meta.update({'prompt_sha256': sha(sys_prompt.encode()), 'model': MODEL,
                 'scorer_sha256': sha(Path(__file__).read_bytes()),
                 'agent_sha256': sha((ROOT/'services/api/app/learning_agent.py').read_bytes()),
                 'adapter_sha256': sha((ROOT/'services/api/app/agent_app.py').read_bytes())})
    path = args.output.resolve()
    # Prevent accidental publication of source data/outputs or overwriting notebook files.
    if path.suffix != '.jsonl' or not path.is_relative_to((ROOT/'.linguisnap-agent').resolve()):
        raise SystemExit('Use a .jsonl output inside the ignored .linguisnap-agent directory.')
    path.parent.mkdir(parents=True,exist_ok=True)
    manifest=path.with_suffix('.manifest.json'); summary=path.with_suffix('.summary.json')
    rows=[]
    if args.resume:
        if not manifest.exists() or json.loads(manifest.read_text()) != meta:
            raise SystemExit('Resume refused: manifest missing or configuration changed.')
        if path.exists():
            rows=[json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    else:
        if any(p.exists() for p in (path,manifest,summary)):
            raise SystemExit('Output already exists. Use --resume or a new output name.')
        dump(manifest,meta)
    done={r['id'] for r in rows}
    if len(done)!=len(rows) or not done.issubset({c['id'] for c in cases}):
        raise SystemExit('Unexpected or duplicate IDs in saved results.')
    complete=make_complete(key)
    with path.open('a',encoding='utf-8') as out, tempfile.TemporaryDirectory() as temp:
        db=Memory(Path(temp)/'benchmark.db')
        for c in cases:
            if c['id'] in done:
                continue
            req=AgentRequest(mode='analyze',engine='agent',text=c['source'],save=False,lang='en-all',systemInstruction=sys_prompt)
            r=await run(req,db,complete)
            # Authentication/quota problems are infrastructure aborts, not linguistic scores.
            if any(e.get('provider_status') in (401,403,429) for e in r['trace']):
                dump(summary,summarize(rows))
                raise SystemExit('Provider auth/rate/quota error: partial results saved. Fix and rerun with --resume.')
            analysis=r['analysis']
            row={**c,'analysis':analysis,'valid_analysis':bool(analysis and analysis.get('words')),
                 'counts':score(c['gold'],analysis),'stop_reason':r['stop_reason'],'metrics':r['metrics']}
            rows.append(row)
            out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
            dump(summary,summarize(rows))
            print(f"{len(rows)}/{len(cases)} {c['id']} {r['stop_reason']} {r['metrics']['latency_ms']:.1f} ms",flush=True)
    report=summarize(rows); dump(summary,report)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    print(f'Raw: {path}\nManifest: {manifest}\nSummary: {summary}')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path,default=ROOT/'.linguisnap-agent/sigmorphon-2023')
    p.add_argument('--per-language',type=int,default=20)
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--output',type=Path,default=ROOT/'.linguisnap-agent/glossing.jsonl')
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--self-test',action='store_true')
    p.add_argument('--resume',action='store_true')
    p.add_argument('--ack-noncommercial',action='store_true',help='Confirm noncommercial research and permission to send selected source text to DeepSeek.')
    args=p.parse_args()
    if args.self_test:
        self_test();return
    if args.per_language<1:
        p.error('--per-language must be positive')
    cases,meta=prepare(args.dataset.resolve(),args.per_language,args.seed)
    print(json.dumps(meta,ensure_ascii=False,indent=2),flush=True)
    print(f'Prepared {len(cases)} examples; no gold/translation is included in model input.',flush=True)
    if args.prepare_only:
        return
    if not args.ack_noncommercial:
        p.error('Review dataset licenses and DeepSeek data handling first, then acknowledge --ack-noncommercial.')
    asyncio.run(live(args,cases,meta))


if __name__=='__main__':
    main()
