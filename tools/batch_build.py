"""Resume a collection build with isolated worker processes (MuPDF is not thread-safe)."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
from multiprocessing import get_context
import argparse,json,types,os
import build_lessons as b

def run(job):
 g,u,z,out=job;b.OUT=Path(out)
 return b.process_unit(g,u,Path(z),types.SimpleNamespace(check=False,no_images=False,pdf=None,ranges=None,ocr=False,no_ocr=True))

def complete(out,g,u,report,zip_path):
 row=report.get(f'g{g}u{u}',{})
 if row.get('text_cleanup_version')!=b.CLEANUP_VERSION:return False
 if row.get('zip_sha256')!=b.digest_file(zip_path):return False
 if row.get('status') not in ('ok','warn') or not row.get('lessons'):return False
 folder=out/f'grade{g}'/f'unit{u}'
 try:
  for lesson in row['lessons']:
   n=lesson['lesson'];p=folder/f'lesson_{n:02d}'/f'lesson_{n:02d}.json';d=json.loads(p.read_text(encoding='utf-8'))
   if d.get('schema_version')!='2.0' or not d.get('pages'):return False
   if any(not (p.parent/x['source_page_pdf']).is_file() or 'source_page_index' not in x for x in d['pages']):return False
   for page in d['pages']:
    names=[page.get('reference_image','')]+[x['file'] for x in page['images']]
    names += [a[k] for a in page['embedded_assets'] for k in ('file','mask_file','rgba_file') if a.get(k)]
    if any(not name or not (p.parent/name).is_file() for name in names):return False
  return True
 except (OSError,KeyError,ValueError):return False

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);ap.add_argument('--workers',type=int,default=3);o=ap.parse_args();o.output.mkdir(parents=True,exist_ok=True);rp=o.output/'_report.json';report=json.loads(rp.read_text(encoding='utf-8')) if rp.exists() else {};jobs=[]
 for g,u,z,notes in b.list_zips():
  if complete(o.output,g,u,report,z):print(f'G{g}U{u}: retained completed output',flush=True)
  else:jobs.append((g,u,str(z),str(o.output.resolve())))
 with ProcessPoolExecutor(max_workers=max(1,min(o.workers,4)),mp_context=get_context('spawn')) as pool:
  futures={pool.submit(run,j):j for j in jobs}
  for f in as_completed(futures):
   j=futures[f]
   try:r=f.result()
   except Exception as e:r={'grade':j[0],'unit':j[1],'status':'error','error':str(e),'lessons':[]}
   key=f'g{j[0]}u{j[1]}';report[key]=r;tmp=rp.with_suffix('.writing');tmp.write_text(json.dumps(report,ensure_ascii=False,indent=1),encoding='utf-8');os.replace(tmp,rp);print(key,r['status'],len(r['lessons']),r.get('error',''),flush=True)
 print('BUILD FINISHED',len(report),'units',sum(len(r['lessons']) for r in report.values()),'lessons',flush=True)
 return int(any(x['status']=='error' for x in report.values()))

if __name__=='__main__':raise SystemExit(main())
