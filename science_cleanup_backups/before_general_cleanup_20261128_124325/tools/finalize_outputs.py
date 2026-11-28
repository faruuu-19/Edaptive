"""Publish an audit summary only after the independent preservation check passes."""
from pathlib import Path
import argparse,json,os,shutil
import build_lessons as b

def main():
 ap=argparse.ArgumentParser();ap.add_argument('output',type=Path);ap.add_argument('--validation',type=Path,required=True);o=ap.parse_args();audit=json.loads(o.validation.read_text(encoding='utf-8'));rp=o.output/'_report.json';report=json.loads(rp.read_text(encoding='utf-8'))
 if set(audit)!=set(report):raise SystemExit('validation does not cover the collection')
 if any(v.get('errors') or not v.get('strict_reference_crops') for v in audit.values()):raise SystemExit('preservation validation has unresolved errors')
 summary={'units':len(report),'lessons':0,'pages':0,'crops':0,'native_assets':0,'ocr_pages':0,'ocr_added_lines':0,'low_confidence_ocr_lines':0,'pages_requiring_review':0,'preservation_errors':0,'source_archives_verified':0,'script_sha256':b.digest_file(Path(b.__file__)),'ocr_scope':'automatic sparse-page pass (<40 native words); use --ocr-all or OCR enrichment --all-pages to inspect lettering on mixed-content pages'}
 archives={(g,u):z for g,u,z,_ in b.list_zips()}
 for key,r in report.items():
  r['zip_sha256']=b.digest_file(archives[(r['grade'],r['unit'])])
  folder=o.output/f"grade{r['grade']}"/f"unit{r['unit']}";source=b.student_candidates(b.EXTRACTED/f"grade{r['grade']}"/f"unit{r['unit']}")[0]
  if b.digest_file(source)!=b.digest_file(folder/'source_student.pdf'):raise SystemExit(f'{key}: original PDF archive mismatch')
  summary['source_archives_verified']+=1;r['review_pages']=[]
  for row in r['lessons']:
   n=row['lesson'];p=folder/f'lesson_{n:02d}'/f'lesson_{n:02d}.json';d=json.loads(p.read_text(encoding='utf-8'));row['flags']=d['warnings'];row['images']=len(d['images']);row['paragraphs']=len(d['paragraphs']);row['labels']=len(d['diagram_labels']);summary['lessons']+=1
   for page in d['pages']:
    summary['pages']+=1;summary['crops']+=len(page['images']);summary['native_assets']+=len(page['embedded_assets']);summary['ocr_pages']+=int('ocr_lines' in page);summary['ocr_added_lines']+=len(page.get('ocr_additions',[]));summary['low_confidence_ocr_lines']+=len(page.get('ocr_low_confidence',[]));summary['pages_requiring_review']+=int(bool(page['warnings']))
    if page['warnings']:r['review_pages'].append({'pdf_page':page['pdf_page'],'warnings':page['warnings']})
  r['status']='warn' if r['review_pages'] else 'ok';r['preservation_verified']=True
 if summary['pages']!=sum(v['pages'] for v in audit.values()):raise SystemExit('page counts disagree with validation')
 tmp=rp.with_suffix('.final.tmp');tmp.write_text(json.dumps(report,ensure_ascii=False,indent=1),encoding='utf-8');os.replace(tmp,rp)
 shutil.copyfile(o.validation,o.output/'preservation_validation.json');(o.output/'validation_summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
