"""Add local OCR candidates to existing page-wise JSON, retaining source text and all images."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
from multiprocessing import get_context
import argparse,json,os
import pymupdf
import build_lessons as b

def work(job):
 root,g,u,every=job;folder=Path(root)/f'grade{g}'/f'unit{u}';count=0;details=[]
 files=sorted(folder.glob('lesson_*/lesson_*.json'));documents=[json.loads(f.read_text(encoding='utf-8')) for f in files];book=b.Book(folder/'source_student.pdf');indices=sorted({p['pdf_page']-1 for d in documents for p in d['pages']});body=b.body_font_size(book,min(indices),max(indices));policy=b.make_cleanup_policy(book,indices,body,{d['pdf_pages'][0]-1:d['lesson_title'] for d in documents})
 for file in sorted(folder.glob('lesson_*/lesson_*.json')):
  d=json.loads(file.read_text(encoding='utf-8'));changed=False
  with pymupdf.open(file.parent/d['pages'][0]['source_page_pdf']) as source:
   for page in d['pages']:
    if 'ocr_lines' in page:continue
    if not every and len(b.tokens(page['source_text']))>=40:continue
    native=page.get('text_blocks',[])
    try:
     b.enrich_ocr(page,source[page['source_page_index']],native)
     if d.get('text_cleanup_version'):b.apply_text_cleanup(book,page['pdf_page']-1,page,d['lesson_title'],body,page['pdf_page']==d['pdf_pages'][0],policy)
    except Exception as e:page['warnings'].append(f'OCR unavailable or failed: {e}')
    changed=True;count+=1;details.append({'page':page['pdf_page'],'additions':len(page.get('ocr_additions',[])),'low_confidence':len(page.get('ocr_low_confidence',[]))})
  if changed:
   d['warnings']=[f"page {p['pdf_page']}: {w}" for p in d['pages'] for w in p['warnings']];d['review_required']=bool(d['warnings']);tmp=file.with_suffix('.ocr.tmp');tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(tmp,file)
 book.doc.close()
 return f'g{g}u{u}',{'processed_pages':count,'details':details}

def main():
 ap=argparse.ArgumentParser();ap.add_argument('output',type=Path);ap.add_argument('--workers',type=int,default=3);ap.add_argument('--all-pages',action='store_true');o=ap.parse_args();rp=o.output/'_report.json';report=json.loads(rp.read_text(encoding='utf-8'));jobs=[(str(o.output),r['grade'],r['unit'],o.all_pages) for r in report.values() if r['status']!='error'];audit={}
 with ProcessPoolExecutor(max_workers=max(1,min(4,o.workers)),mp_context=get_context('spawn')) as pool:
  for f in as_completed([pool.submit(work,j) for j in jobs]):
   k,r=f.result();audit[k]=r;report[k]['ocr']=r
   if r['processed_pages']:report[k]['status']='warn'
   temp=rp.with_suffix('.ocr.tmp');temp.write_text(json.dumps(report,ensure_ascii=False,indent=1),encoding='utf-8');os.replace(temp,rp);print(k,r,flush=True)
 (o.output/'ocr_report.json').write_text(json.dumps(audit,indent=1),encoding='utf-8');print('OCR FINISHED',sum(r['processed_pages'] for r in audit.values()),'pages',flush=True)
if __name__=='__main__':main()
