"""Prepare source-traceable, reformatted lab records for ONE MIMIC-IV demo subject.

No AI, invented measurements, original-hospital branding, or date unshifting.
Outputs contain deidentified medical data: keep the destination private/ignored.
"""
import argparse
import csv
import gzip
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.request import urlopen

BASE = 'https://physionet.org/files/mimic-iv-demo/2.2/'
FILES = ['LICENSE.txt','SHA256SUMS.txt','hosp/patients.csv.gz','hosp/admissions.csv.gz',
         'hosp/d_labitems.csv.gz','hosp/labevents.csv.gz','hosp/diagnoses_icd.csv.gz','hosp/d_icd_diagnoses.csv.gz']
LABELS = {'Platelet Count','Hemoglobin','White Blood Cells','Glucose','Creatinine',
          'Urea Nitrogen','Sodium','Potassium','Hematocrit','C-Reactive Protein','% Hemoglobin A1c',
          'Alanine Aminotransferase (ALT)','Cholesterol, LDL, Calculated','Cholesterol, HDL',
          'Cholesterol, Total','Triglycerides'}


def result_text(row):
    # MIMIC can redact the text `value` while retaining its actual structured
    # numeric `valuenum`. Read that source column; never invent a replacement.
    return row['value'] if re.fullmatch(r'[<>]=?\s*[+-]?\d+(?:\.\d+)?|[+-]?\d+(?:\.\d+)?',row['value']) else row['valuenum']


def read_rows(root, table):
    with gzip.open(root / ('hosp/'+table+'.csv.gz'), 'rt', newline='') as stream:
        return list(csv.DictReader(stream))


def download(root):
    for name in FILES:
        target = root/name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            with urlopen(BASE+name, timeout=45) as response:
                content=response.read(40_000_001)
            if len(content)>40_000_000:
                raise ValueError('Unexpected download size')
            target.write_bytes(content)
    for line in (root/'SHA256SUMS.txt').read_text().splitlines():
        checksum,name=line.split(maxsplit=1)
        target=root/name.lstrip('*')
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest()!=checksum:
            raise ValueError('Source checksum mismatch: '+name)


def prepare(root, subject, destination, count=8):
    patient=next((p for p in read_rows(root,'patients') if p['subject_id']==subject),None)
    if patient is None: raise ValueError('Subject is not in the open demo')
    items={r['itemid']:r for r in read_rows(root,'d_labitems')}
    daily=defaultdict(list)
    for row in read_rows(root,'labevents'):
        item=items[row['itemid']]
        if (row['subject_id']==subject and item['label'] in LABELS and item['fluid']=='Blood'
                and row['valuenum'] and row['valueuom']):
            daily[row['charttime'][:10]].append(row)
    days=sorted(d for d,rs in daily.items() if len({r['itemid'] for r in rs})>=6)
    if len(days)<count: raise ValueError('Insufficient repeated lab panels')
    # Six evenly spaced dates plus the two preceding latest dates: long-term + recent changes.
    chosen=sorted({days[round(i*(len(days)-1)/(count-3))] for i in range(count-2)} | set(days[-3:]))
    # Retain the sparse long-term diabetes marker, an actual lipid panel and recent CRP.
    for label, policy in [('% Hemoglobin A1c','all'),('Cholesterol, HDL','first'),('C-Reactive Protein','last')]:
        dates=sorted(d for d,rs in daily.items() if any(items[r['itemid']]['label']==label for r in rs))
        if dates:
            extra=dates if policy=='all' else dates[:1] if policy=='first' else dates[-1:]
            chosen=sorted(set(chosen)|set(extra))
    destination.mkdir(parents=True,exist_ok=True)
    reports=[]
    for day in chosen:
        # One latest recorded reading per analyte/unit on this date. Preserve each collection time.
        latest={}
        for row in sorted(daily[day],key=lambda r:(r['charttime'],int(r['labevent_id']))):
            latest[(row['itemid'],row['valueuom'])]=row
        selected=sorted(latest.values(),key=lambda r:(items[r['itemid']]['label'],r['valueuom']))
        lines=['MIMIC-IV DEMO - REFORMATTED LABORATORY RECORD',
            'Source: MIMIC-IV Clinical Database Demo v2.2, PhysioNet',
            'Source URL: https://physionet.org/content/mimic-iv-demo/2.2/',
            'Deidentified patient ID: '+subject, 'Report date: '+day,
            'Dates are shifted in the source dataset; do not interpret these as real calendar dates.',
            'This is a selected, reformatted record, not an original hospital report.',
            'One latest Blood laboratory reading per analyte/unit on this date is shown.',
            'When the source value text is redacted, the result comes directly from its recorded valuenum column.',
            'Missing reference bounds are not supplied or inferred.', '',
            'Test | Result | Unit | Reference interval']
        for row in selected:
            low,high=row['ref_range_lower'],row['ref_range_upper']
            reference=f'{low} - {high}' if low and high else ('>= '+low if low else '<= '+high if high else 'Not recorded')
            lines.append(' | '.join([items[row['itemid']]['label'],result_text(row),row['valueuom'],reference]))
        lines.extend(['', 'Source provenance (collection timestamps and identifiers, not additional test results):'])
        for row in selected:
            numeric_note='; result uses source valuenum (text value redacted)' if result_text(row)!=row['value'] else ''
            lines.append(f"{items[row['itemid']]['label']}: collected {row['charttime']}; source event {row['labevent_id']}{numeric_note}")
        name='MIMIC_Labs_'+day+'.txt'
        text='\n'.join(lines)+'\n'
        (destination/name).write_text(text,encoding='utf-8')
        reports.append({'filename':name,'date':day,'rows':selected,
                        'sha256':hashlib.sha256(text.encode()).hexdigest()})
    manifest={'source':BASE,'license':'ODbL-1.0','subject_id':subject,
        'anchor_age':patient['anchor_age'],'anchor_year':patient['anchor_year'],
        'sex':patient['gender'],'selection':'Evenly spaced and recent dates plus sparse HbA1c, lipid and CRP panels; latest Blood reading per analyte/unit/day',
        'reports':reports}
    diagnoses=read_rows(root,'diagnoses_icd')
    titles={(r['icd_code'],r['icd_version']):r['long_title'] for r in read_rows(root,'d_icd_diagnoses')}
    visits=sorted((r for r in read_rows(root,'admissions') if r['subject_id']==subject),key=lambda r:r['admittime'])[-3:]
    lines=['MIMIC-IV DEMO - RECORDED ENCOUNTER DIAGNOSIS HISTORY',
        'Report date: '+visits[-1]['dischtime'][:10],
        'Source: MIMIC-IV Clinical Database Demo v2.2, PhysioNet',
        'Deidentified patient ID: '+subject,
        'Selected diagnosis-code entries from the last three hospital encounters.',
        'Dates are shifted in the source. These are historical recorded codes, not new diagnoses or confirmation of current disease.',
        'No original free-text clinical notes or medication instructions are available in this extract.','']
    recorded=[]
    for visit in visits:
        rows=sorted((r for r in diagnoses if r['subject_id']==subject and r['hadm_id']==visit['hadm_id']),key=lambda r:int(r['seq_num']))
        relevant=[r for r in rows if int(r['seq_num'])<=2 or any(k in titles[(r['icd_code'],r['icd_version'])].lower() for k in ('diabet','kidney','ulcer'))][:6]
        lines.append('Hospital encounter: '+visit['admittime']+' to '+visit['dischtime']+'; source admission '+visit['hadm_id'])
        for row in relevant:
            title=titles[(row['icd_code'],row['icd_version'])]
            lines.append('Recorded condition: '+title+' (ICD-'+row['icd_version']+' '+row['icd_code']+'); encounter date: '+visit['admittime'][:10])
            recorded.append({**row,'title':title,'date':visit['admittime'][:10]})
    text='\n'.join(lines)+'\n';name='MIMIC_Encounter_History.txt'
    (destination/name).write_text(text,encoding='utf-8')
    reports.append({'filename':name,'date':visits[-1]['dischtime'][:10],'rows':[],
        'diagnoses':recorded,'sha256':hashlib.sha256(text.encode()).hexdigest()})
    (destination/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    (destination/'LICENSE.txt').write_bytes((root/'LICENSE.txt').read_bytes())
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path('docs/private/day20/mimic'))
    parser.add_argument('--output',type=Path,default=Path('docs/private/day20/mimic-profile'))
    parser.add_argument('--subject',required=True,help='One deidentified subject_id selected from the open demo')
    args=parser.parse_args()
    download(args.source)
    result=prepare(args.source,args.subject,args.output)
    print(json.dumps({'reports':len(result['reports']),'measurements':sum(len(r['rows']) for r in result['reports']),
                      'first':min(r['date'] for r in result['reports']),'last':max(r['date'] for r in result['reports'])}))
