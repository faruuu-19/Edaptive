"""Regenerate all lesson text using shared rules; never rewrite source PDFs or images."""
from pathlib import Path
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
from multiprocessing import get_context
import argparse,json,copy,hashlib,os,traceback,shutil
import build_lessons as b
from text_cleanup import section_intervals,VERSION

def sha(p):return b.digest_file(p)
def atomic(path,data):
 path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix(path.suffix+'.writing');temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(temp,path)

def process(job):
 root,stage,g,u=map(str,job);root,stage=Path(root),Path(stage);g,u=int(g),int(u);folder=root/f'grade{g}'/f'unit{u}';files=sorted(folder.glob('lesson_*/lesson_*.json'));report={'grade':g,'unit':u,'status':'ok','lessons':[],'removed_counts':{},'excluded_sections':[]}
 try:
  book=b.Book(folder/'source_student.pdf');source_docs=[(p,json.loads(p.read_text(encoding='utf-8'))) for p in files]
  _,toc,extras,last_toc=b.find_toc(book);chapters=b.resolve_chapters(book,toc,b.detect_openers(book,last_toc),[])
  intervals=section_intervals(book,toc,extras,chapters);excluded={i for section in intervals for i in range(section['start_index'],section['end_index']+1)}
  for section in intervals:
   report['excluded_sections'].append({**section,'source_pdf':'source_student.pdf','pages':[{'pdf_page':i+1,'source_page_index':i,'source_text':book.doc[i].get_text()} for i in range(section['start_index'],section['end_index']+1)]})
  indices=sorted({page['pdf_page']-1 for _,doc in source_docs for page in doc['pages']} - excluded)
  if not indices:raise ValueError('No content pages remain')
  body=b.body_font_size(book,min(indices),max(indices));policy=b.make_cleanup_policy(book,indices,body,{idx:title for _,title,idx in chapters})
  counts=Counter();active_pages=0;removed_pages=0
  for path,old in source_docs:
   doc=copy.deepcopy(old);before=sha(path);clean_pages=[];omitted=[];removals=[]
   for old_page in old['pages']:
    idx=old_page['pdf_page']-1
    if old_page['source_text']!=book.doc[idx].get_text():raise ValueError(f'Page {idx+1}: stored source text no longer matches source PDF')
    if idx in excluded:
     omitted.append(copy.deepcopy(old_page));removed_pages+=1;continue
    page=copy.deepcopy(old_page)
    b.apply_text_cleanup(book,idx,page,doc['lesson_title'],body,idx==old['pdf_pages'][0]-1,policy)
    page.pop('display_text',None)
    assert page['source_text']==old_page['source_text']
    for key in ('images','embedded_assets','reference_image','reference_sha256','reference_crops'):
     assert page.get(key)==old_page.get(key),f'Unexpected image/reference change: {key}'
    removals.extend({'pdf_page':idx+1,**item} for item in page['text_cleanup']['removed']);clean_pages.append(page);active_pages+=1
   if not clean_pages:raise ValueError(f'{path.name}: cleanup would leave an empty lesson; review section evidence')
   doc['pages']=clean_pages;doc['text']='\n\n'.join(p['text'] for p in clean_pages);doc['clean_text']=doc['text'];doc['text_cleanup_version']=VERSION
   doc['paragraphs']=[{'pdf_page':p['pdf_page'],**item} for p in clean_pages for item in p['paragraphs']]
   doc['diagram_labels']=[{'pdf_page':p['pdf_page'],'text':t} for p in clean_pages for t in p['diagram_labels']]
   doc['text_cleanup']={'version':VERSION,'removed':removals,'counts':dict(Counter(x['reason'] for x in removals)),'source_fields_preserved':True,'image_assets_unchanged':True}
   if omitted:doc.setdefault('excluded_pages',[]).extend(omitted);doc['images']=[im for p in clean_pages for im in p['images']]
   if 'reconstruction' in doc:doc['derived_view_invalidated']='Reconstruction cache removed after general text regeneration';doc.pop('reconstruction')
   counts.update(x['reason'] for x in removals);rel=path.relative_to(root);target=stage/rel;atomic(target,doc)
   report['lessons'].append({'path':str(rel),'before_sha256':before,'after_sha256':sha(target),'pages':len(clean_pages),'removed_counts':doc['text_cleanup']['counts']})
  report.update(removed_counts=dict(counts),content_pages=active_pages,exported_pages_excluded=removed_pages,section_page_count=len(excluded),body_font_size=body)
  atomic(stage/f'grade{g}'/f'unit{u}'/'text_cleanup_audit.json',report);book.doc.close()
 except Exception as e:report['status']='error';report['error']=str(e);report['traceback']=traceback.format_exc()
 return report

def main():
 ap=argparse.ArgumentParser();ap.add_argument('root',type=Path);ap.add_argument('--stage',type=Path,required=True);ap.add_argument('--workers',type=int,default=2);ap.add_argument('--apply',action='store_true');ap.add_argument('--backup',type=Path);o=ap.parse_args()
 if o.apply:
  report=json.loads((o.stage/'text_cleanup_report.json').read_text(encoding='utf-8'))
  if any(r['status']!='ok' for r in report['units']):raise SystemExit('Staged errors must be resolved first')
  if not o.backup or not (o.backup/'manifest.json').exists():raise SystemExit('Verified rollback snapshot required')
  backup_manifest=json.loads((o.backup/'manifest.json').read_text(encoding='utf-8-sig'));saved={x['path'].replace('\\','/'):x['sha256'].lower() for x in backup_manifest}
  # Check all originals and all backups before publishing any changed JSON.
  for unit in report['units']:
   for item in unit['lessons']:
    rel=Path(item['path']);live=o.root/rel;source=o.stage/rel;key='science_output_v2/'+rel.as_posix()
    if sha(live)!=item['before_sha256'] or sha(source)!=item['after_sha256']:raise SystemExit(f'File changed since staging: {rel}')
    backed=o.backup/'science_output_v2'/rel
    if saved.get(key)!=sha(backed) or saved.get(key)!=item['before_sha256']:raise SystemExit(f'Rollback snapshot mismatch: {rel}')
  applied=[]
  try:
   for unit in report['units']:
    for item in unit['lessons']:
     rel=Path(item['path']);live=(o.root/rel).resolve();expected=(o.root/rel.parent).resolve()
     if live.parent!=expected or not live.is_relative_to(o.root.resolve()):raise SystemExit('Unsafe publish target')
     tmp=live.with_suffix('.cleanup.tmp');shutil.copyfile(o.stage/rel,tmp);os.replace(tmp,live);applied.append(rel)
  except Exception:
   for rel in reversed(applied):
    live=o.root/rel;tmp=live.with_suffix('.cleanup.restore.tmp');shutil.copyfile(o.backup/'science_output_v2'/rel,tmp);os.replace(tmp,live)
   raise
  for unit in report['units']:
   rel=Path(f"grade{unit['grade']}/unit{unit['unit']}/text_cleanup_audit.json");shutil.copyfile(o.stage/rel,o.root/rel)
  shutil.copyfile(o.stage/'text_cleanup_report.json',o.root/'text_cleanup_report.json')
  rp=o.root/'_report.json'
  if rp.exists():
   existing=json.loads(rp.read_text(encoding='utf-8'))
   for unit in report['units']:
    key=f"g{unit['grade']}u{unit['unit']}"
    if key not in existing:continue
    existing[key]['text_cleanup_version']=VERSION;existing[key]['text_cleanup_counts']=unit['removed_counts']
    for row in existing[key].get('lessons',[]):
     file=o.root/f"grade{unit['grade']}"/f"unit{unit['unit']}"/f"lesson_{row['lesson']:02d}"/f"lesson_{row['lesson']:02d}.json";d=json.loads(file.read_text(encoding='utf-8'));row['paragraphs']=len(d['paragraphs']);row['labels']=len(d['diagram_labels'])
   atomic(rp,existing)
  from readonly_lesson_viewer import render
  template=Path(__file__).with_name('readonly_slideshow_template.html')
  for unit in report['units']:
   for item in unit['lessons']:
    folder=(o.root/Path(item['path'])).parent
    if (folder/'review.html').exists():render(folder,template)
  print('APPLIED',report['summary'],flush=True);return
 jobs=[]
 for gd in sorted(o.root.iterdir()):
  if not gd.is_dir() or not __import__('re').fullmatch(r'grade\d+',gd.name):continue
  for ud in sorted(gd.iterdir()):
   if ud.is_dir() and __import__('re').fullmatch(r'unit\d+',ud.name):jobs.append((str(o.root),str(o.stage),int(gd.name[5:]),int(ud.name[4:])))
 rows=[]
 with ProcessPoolExecutor(max_workers=max(1,min(o.workers,3)),mp_context=get_context('spawn')) as pool:
  for future in as_completed([pool.submit(process,j) for j in jobs]):
   r=future.result();rows.append(r);print(f"G{r['grade']}U{r['unit']}",r['status'],r.get('removed_counts'),r.get('error',''),flush=True)
 counts=Counter()
 for r in rows:counts.update(r.get('removed_counts',{}))
 summary={'units':len(rows),'lessons':sum(len(r['lessons']) for r in rows),'content_pages':sum(r.get('content_pages',0) for r in rows),'errors':sum(r['status']!='ok' for r in rows),'removed_counts':dict(counts),'exported_pages_excluded':sum(r.get('exported_pages_excluded',0) for r in rows),'nonlesson_source_pages_indexed':sum(r.get('section_page_count',0) for r in rows)}
 atomic(o.stage/'text_cleanup_report.json',{'version':VERSION,'summary':summary,'units':sorted(rows,key=lambda r:(r['grade'],r['unit']))});print('STAGED',summary,flush=True)
 if summary['errors']:raise SystemExit(1)
if __name__=='__main__':main()
