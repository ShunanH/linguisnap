#!/usr/bin/env python3
"""Paired language-context ablation and high-resource controlled diagnostic.
Place beside the unchanged eval_glossing.py in scripts/. Requires existing project deps.
The high-resource references are assistant-authored, not independently gold-validated.
"""
from __future__ import annotations
import argparse, asyncio, hashlib, json, os, random, sys, tempfile
from collections import Counter
from pathlib import Path
import eval_glossing as base

ROOT = base.ROOT
LOW = dict(base.LANGS)
HIGH = {'German':'de', 'Spanish':'es', 'French':'fr'}
# Each line: surface sentence | surface segmentation | conventional reference gloss.
# Intentionally conservative segmentation; fused/irregular forms can remain one unit.
REFERENCE = {
'German': '''Ich lerne Deutsch . | Ich lern-e Deutsch . | 1SG.NOM learn-PRS.1SG German .
Du spielst Gitarre . | Du spiel-st Gitarre . | 2SG.NOM play-PRS.2SG guitar .
Wir wohnen in Berlin . | Wir wohn-en in Berlin . | 1PL.NOM live-PRS.1PL in Berlin .
Die Kinder spielen draußen . | Die Kind-er spiel-en draußen . | DEF.PL.NOM child-PL play-PRS.3PL outside .
Sie kaufte ein Buch . | Sie kauf-te ein Buch . | 3SG.F.NOM buy-PST.3SG INDF.N.SG.ACC book .
Ich machte das gestern . | Ich mach-te das gestern . | 1SG.NOM do-PST.1SG DEM.N.SG.ACC yesterday .
Wir haben Deutsch gelernt . | Wir hab-en Deutsch ge-lern-t . | 1PL.NOM AUX-PRS.1PL German PTCP-learn-PTCP .
Er hat gestern gespielt . | Er hat gestern ge-spiel-t . | 3SG.M.NOM AUX.PRS.3SG yesterday PTCP-play-PTCP .
Ich helfe dem Kind . | Ich helf-e dem Kind . | 1SG.NOM help-PRS.1SG DEF.N.SG.DAT child .
Sie dankt ihrer Mutter . | Sie dank-t ihr-er Mutter . | 3SG.F.NOM thank-PRS.3SG POSS.3SG.F-DAT.F.SG mother .
Er schenkt dem Kind ein Buch . | Er schenk-t dem Kind ein Buch . | 3SG.M.NOM give-PRS.3SG DEF.N.SG.DAT child INDF.N.SG.ACC book .
Ich sehe den Hund . | Ich seh-e den Hund . | 1SG.NOM see-PRS.1SG DEF.M.SG.ACC dog .
Die kleine Katze schläft . | Die klein-e Katze schläft . | DEF.F.SG.NOM small-NOM.F.SG cat sleep.PRS.3SG .
Die kleinen Katzen schlafen . | Die klein-en Katze-n schlaf-en . | DEF.PL.NOM small-NOM.PL cat-PL sleep-PRS.3PL .
Das Buch ist interessant . | Das Buch ist interessant . | DEF.N.SG.NOM book be.PRS.3SG interesting .
Ich kann heute kommen . | Ich kann heute komm-en . | 1SG.NOM can.PRS.1SG today come-INF .
Wir arbeiten nicht heute . | Wir arbeit-en nicht heute . | 1PL.NOM work-PRS.1PL NEG today .
Er wohnt dort . | Er wohn-t dort . | 3SG.M.NOM live-PRS.3SG there .
Mein Bruder kocht Suppe . | Mein Bruder koch-t Suppe . | POSS.1SG brother cook-PRS.3SG soup .
Die Lehrerin erklärt alles . | Die Lehrer-in erklär-t alles . | DEF.F.SG.NOM teacher-F explain-PRS.3SG everything .''',
'Spanish': '''Aprendo español . | Aprend-o español . | learn-PRS.1SG Spanish .
Tocas la guitarra . | Toc-as la guitarra . | play-PRS.2SG DEF.F.SG guitar .
Vivimos en Madrid . | Viv-imos en Madrid . | live-PRS.1PL in Madrid .
Los niños juegan fuera . | Los niñ-o-s juegan fuera . | DEF.M.PL child-M-PL play.PRS.3PL outside .
Ella compró un libro . | Ella compr-ó un libro . | 3SG.F buy-PST.3SG INDF.M.SG book .
Ayer trabajé mucho . | Ayer trabaj-é mucho . | yesterday work-PST.1SG much .
Hemos aprendido español . | Hemos aprend-ido español . | AUX.PRS.1PL learn-PTCP Spanish .
Él ha jugado hoy . | Él ha jug-ado hoy . | 3SG.M AUX.PRS.3SG play-PTCP today .
Ayudo al niño . | Ayud-o al niñ-o . | help-PRS.1SG to.DEF.M.SG child-M .
Ella agradece a su madre . | Ella agradec-e a su madre . | 3SG.F thank-PRS.3SG to POSS.3 mother .
Le regalo un libro . | Le regal-o un libro . | 3SG.DAT give-PRS.1SG INDF.M.SG book .
Veo un perro . | Ve-o un perr-o . | see-PRS.1SG INDF.M.SG dog-M .
La gata pequeña duerme . | La gat-a pequeñ-a duerme . | DEF.F.SG cat-F small-F sleep.PRS.3SG .
Las gatas pequeñas duermen . | Las gat-a-s pequeñ-a-s duermen . | DEF.F.PL cat-F-PL small-F-PL sleep.PRS.3PL .
El libro es interesante . | El libro es interesante . | DEF.M.SG book be.PRS.3SG interesting .
Puedo venir hoy . | Puedo ven-ir hoy . | can.PRS.1SG come-INF today .
No trabajamos hoy . | No trabaj-amos hoy . | NEG work-PRS.1PL today .
Ella vivía allí . | Ella viv-ía allí . | 3SG.F live-IPFV.PST.3SG there .
Mi hermano cocina sopa . | Mi herman-o cocin-a sopa . | POSS.1SG sibling-M cook-PRS.3SG soup .
Espero que vengas mañana . | Esper-o que veng-as mañana . | hope-PRS.1SG COMP come-SBJV.PRS.2SG tomorrow .''',
'French': '''Nous parlons français . | Nous parl-ons français . | 1PL speak-PRS.1PL French .
Tu joues de la guitare . | Tu jou-es de la guitare . | 2SG play-PRS.2SG of DEF.F.SG guitar .
Nous habitons à Paris . | Nous habit-ons à Paris . | 1PL live-PRS.1PL in Paris .
Les enfants jouent dehors . | Les enfant-s jou-ent dehors . | DEF.PL child-PL play-PRS.3PL outside .
Elle acheta un livre . | Elle achet-a un livre . | 3SG.F buy-PST.3SG INDF.M.SG book .
Hier nous travaillions beaucoup . | Hier nous travaill-ions beaucoup . | yesterday 1PL work-IPFV.PST.1PL much .
Nous avons appris le français . | Nous av-ons appris le français . | 1PL AUX-PRS.1PL learn.PTCP DEF.M.SG French .
Il a joué hier . | Il a jou-é hier . | 3SG.M AUX.PRS.3SG play-PTCP yesterday .
Elle aide le garçon . | Elle aid-e le garçon . | 3SG.F help-PRS.3SG DEF.M.SG boy .
Elle remercie sa mère . | Elle remerci-e sa mère . | 3SG.F thank-PRS.3SG POSS.3.F.SG mother .
Je lui donne un livre . | Je lui donn-e un livre . | 1SG 3SG.DAT give-PRS.1SG INDF.M.SG book .
Je regarde le chien . | Je regard-e le chien . | 1SG look-PRS.1SG DEF.M.SG dog .
La petite chatte dort . | La petit-e chatte dort . | DEF.F.SG small-F cat.F sleep.PRS.3SG .
Les petites chattes dorment . | Les petit-e-s chatte-s dorm-ent . | DEF.PL small-F-PL cat.F-PL sleep-PRS.3PL .
Le livre est intéressant . | Le livre est intéressant . | DEF.M.SG book be.PRS.3SG interesting .
Nous pouvons venir demain . | Nous pouv-ons ven-ir demain . | 1PL can-PRS.1PL come-INF tomorrow .
Nous ne travaillons pas demain . | Nous ne travaill-ons pas demain . | 1PL NEG work-PRS.1PL NEG tomorrow .
Elle habitait ici . | Elle habit-ait ici . | 3SG.F live-IPFV.PST.3SG here .
Mon frère prépare la soupe . | Mon frère prépar-e la soupe . | POSS.1SG.M sibling prepare-PRS.3SG DEF.F.SG soup .
Il faut que tu viennes . | Il faut que tu vienn-es . | 3SG.M must.PRS.3SG COMP 2SG come-SBJV.PRS.2SG .'''
}


def load_jsonl(p):
    return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]


def high_cases():
    cases=[]
    for lang, block in REFERENCE.items():
        for i,line in enumerate(block.splitlines(),1):
            t,m,g=(v.strip() for v in line.split('|'))
            gold, reason=base.eligible({'t':t,'m':m,'g':g})
            if reason: raise ValueError(f'{lang}:{i}: {reason}')
            if any(base.boundaries(base.SPLIT.split(w['segmentation']),w['surface']) is None for w in gold):
                raise ValueError(f'{lang}:{i}: non-surface reference')
            # Natural punctuation spacing; identical lexical tokens.
            source=t.removesuffix(' .')+'.'
            cases.append({'id':f'{HIGH[lang]}:{i:02d}','language':lang,'source':source,'gold':gold})
    assert len(cases)==60 and len({c['id'] for c in cases})==60
    return cases


def low_cases(path):
    manifest=json.loads(path.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    rows=load_jsonl(path)
    expected={i for lang in manifest['languages'].values() for i in lang['selected_ids']}
    if len(rows)!=60 or len(expected)!=60 or {r['id'] for r in rows}!=expected:
        raise ValueError('Need complete original 60-row benchmark with matching manifest IDs.')
    if manifest['model']!='deepseek-flash' or manifest['scorer_sha256']!=base.sha(Path(base.__file__).read_bytes()):
        raise ValueError('Original model/scorer mismatch; restore original eval_glossing.py.')
    if any(base.score(r['gold'],r['analysis'])!=r['counts'] for r in rows):
        raise ValueError('Original score verification failed.')
    return [{k:r[k] for k in ('id','language','source','gold')} for r in rows],manifest,rows


def summary(rows, langs):
    # Reuse original implementation without altering source file.
    old=base.LANGS
    try:
        base.LANGS=langs
        return base.summarize(rows)
    finally: base.LANGS=old


def paired_report(before, after):
    a={r['id']:r for r in before}; b={r['id']:r for r in after}
    if set(a)!=set(b): raise ValueError('Paired comparison requires every baseline ID.')
    if any(any(a[i][k]!=b[i][k] for k in ('source','gold','language')) for i in a):
        raise ValueError('Paired input mismatch.')
    aa,bb=summary(before,LOW),summary(after,LOW)
    def measures(s):
        return {'schema_validity':s['schema_validity'],'word_gloss_exact_accuracy':s['word_gloss_exact_accuracy'],
                'tag_f1':s['heuristic_grammatical_tag']['f1'],'boundary_f1':s['surface_boundary']['f1'],
                'segmented_word_exact_accuracy':s['surface_segmented_words_exact_accuracy'], 'p50_ms':s['p50_ms']}
    out={}
    for lang in aa:
        x,y=measures(aa[lang]),measures(bb[lang])
        ids=[i for i in a if lang=='ALL' or a[i]['language']==lang]
        wins=Counter('improved' if b[i]['counts'].get('word_gloss_correct',0)>a[i]['counts'].get('word_gloss_correct',0) else 'worsened' if b[i]['counts'].get('word_gloss_correct',0)<a[i]['counts'].get('word_gloss_correct',0) else 'unchanged' for i in ids)
        out[lang]={'n_pairs':len(ids),'baseline':x,'language_aware':y,
                   'delta':{k:y[k]-x[k] if x[k] is not None and y[k] is not None else None for k in x},'sentence_gloss_exact_count_changes':dict(wins)}
    return out


async def live(args,cases,meta,baseline=None):
    key=os.getenv('DEEPSEEK_DEFAULT_KEY','').strip()
    if not key: raise SystemExit('DEEPSEEK_DEFAULT_KEY missing in this terminal.')
    sys.path.insert(0,str(ROOT/'services/api'))
    from app.learning_agent import AgentRequest, Memory, run
    from app.agent_app import make_complete, MODEL
    from eval_assistant import prompt
    sys_prompt=prompt()
    hashes={'prompt_sha256':base.sha(sys_prompt.encode()),'scorer_sha256':base.sha(Path(base.__file__).read_bytes()),
            'agent_sha256':base.sha((ROOT/'services/api/app/learning_agent.py').read_bytes()),
            'adapter_sha256':base.sha((ROOT/'services/api/app/agent_app.py').read_bytes())}
    if MODEL!='deepseek-flash': raise SystemExit('Unexpected model.')
    if baseline:
        for k,v in hashes.items():
            if meta['baseline_manifest'][k]!=v: raise SystemExit(f'Baseline mismatch: {k}; restore the benchmark version before comparing.')
    meta.update(hashes); meta.update({'model':MODEL,'runner_sha256':base.sha(Path(__file__).read_bytes()),'selected_ids':[c['id'] for c in cases]})
    path=args.output.resolve()
    if path.suffix!='.jsonl' or not path.is_relative_to((ROOT/'.linguisnap-agent').resolve()):
        raise SystemExit('Output must be .jsonl inside .linguisnap-agent.')
    path.parent.mkdir(parents=True,exist_ok=True)
    mf=path.with_suffix('.manifest.json'); sf=path.with_suffix('.summary.json'); pf=path.with_suffix('.paired.json')
    rows=[]
    if args.resume:
        if not mf.exists() or json.loads(mf.read_text())!=meta: raise SystemExit('Resume manifest mismatch.')
        if path.exists(): rows=load_jsonl(path)
    else:
        if any(p.exists() for p in (path,mf,sf,pf)): raise SystemExit('Output exists; use --resume or new name.')
        base.dump(mf,meta)
    done={r['id'] for r in rows}; expected={c['id'] for c in cases}
    if len(done)!=len(rows) or not done<=expected: raise SystemExit('Saved IDs invalid.')
    langs=LOW if args.experiment=='ablation' else HIGH
    complete=make_complete(key)
    with path.open('a',encoding='utf-8') as out, tempfile.TemporaryDirectory() as temp:
        db=Memory(Path(temp)/'benchmark.db')
        for c in cases:
            if c['id'] in done: continue
            # Only change the SYSTEM instruction for the ablation; source text remains byte-identical.
            extra=f"\nSource language: {c['language']}. Analyze the original source text in that language.\n" if args.experiment=='ablation' else ''
            req=AgentRequest(mode='analyze',engine='agent',text=c['source'],save=False,lang='en-all',systemInstruction=sys_prompt+extra)
            r=await run(req,db,complete)
            if any(e.get('provider_status') in (401,403,429) for e in r['trace']):
                base.dump(sf,summary(rows,langs)); raise SystemExit('Provider auth/rate/quota failure; fix then --resume.')
            analysis=r['analysis']
            row={**c,'analysis':analysis,'valid_analysis':bool(analysis and analysis.get('words')),'counts':base.score(c['gold'],analysis),'stop_reason':r['stop_reason'],'metrics':r['metrics']}
            rows.append(row);out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
            base.dump(sf,summary(rows,langs))
            print(f"{len(rows)}/{len(cases)} {c['id']} {r['stop_reason']} {r['metrics']['latency_ms']:.1f} ms",flush=True)
    if baseline is not None:
        base.dump(pf,paired_report(baseline,rows));print(f'Paired report: {pf}')
    print(json.dumps(summary(rows,langs),ensure_ascii=False,indent=2))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment',choices=('ablation','high-resource'))
    p.add_argument('--baseline',type=Path,default=ROOT/'.linguisnap-agent/glossing.jsonl')
    p.add_argument('--output',type=Path)
    p.add_argument('--prepare-only',action='store_true');p.add_argument('--self-test',action='store_true')
    p.add_argument('--resume',action='store_true');p.add_argument('--ack-noncommercial',action='store_true')
    p.add_argument('--ack-draft-reference',action='store_true',help='Acknowledge assistant-authored diagnostic references, not independent gold.')
    p.add_argument('--per-language',type=int,default=20,choices=range(1,21),metavar='1..20')
    args=p.parse_args()
    if args.self_test:
        base.self_test(); cases=high_cases()
        for c in cases:
            pred={'words':[{'original':w['surface'],'morphemes':[{'text':x} for x in base.SPLIT.split(w['segmentation'])],'gloss':w['gloss']} for w in c['gold']]}
            s=base.score(c['gold'],pred); assert s['word_gloss_correct']==s['gold_words'] and s.get('boundary_fn',0)==0 and s.get('boundary_fp',0)==0
        print('Extended self-test: PASS (60 reference rows, token/segmentation integrity, perfect-reference scoring).');return
    if not args.experiment: p.error('--experiment required')
    baseline=None
    if args.experiment=='ablation':
        cases,mf,baseline=low_cases(args.baseline)
        meta={'experiment':'paired_language_context','baseline_manifest':mf,'baseline_jsonl_sha256':base.sha(args.baseline.read_bytes()),'condition':'original prompt + source language name in system instruction; original source unchanged'}
    else:
        cases=high_cases();meta={'experiment':'high_resource_diagnostic','reference_status':'assistant-authored draft, not independently validated; controlled everyday examples; not external benchmark','condition':'sentence-only zero-shot; original en-all prompt','reference_sha256':base.sha(json.dumps(cases,ensure_ascii=False,sort_keys=True).encode())}
    if args.per_language<20:
        ids={c['id'] for lang in {c['language'] for c in cases} for c in [r for r in cases if r['language']==lang][:args.per_language]}
        cases=[c for c in cases if c['id'] in ids]
        if baseline is not None: baseline=[r for r in baseline if r['id'] in ids]
    print(f'Prepared {len(cases)} rows for {args.experiment}; no reference glosses sent to model.')
    if args.prepare_only: return
    if args.experiment=='ablation' and not args.ack_noncommercial: p.error('Review dataset rights/API terms; --ack-noncommercial required.')
    if args.experiment=='high-resource' and not args.ack_draft_reference: p.error('Review embedded REFERENCE; --ack-draft-reference required.')
    if args.output is None: p.error('--output required')
    asyncio.run(live(args,cases,meta,baseline))

if __name__=='__main__': main()
