"""Make every generated crop an exact pixel crop of its preserved source reference."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
from multiprocessing import get_context
import argparse,json,os,math,time
from PIL import Image
import pymupdf
import build_lessons as b

def work(job):
 root,g,u=job;folder=Path(root)/f'grade{g}'/f'unit{u}';count=0
 for file in sorted(folder.glob('lesson_*/lesson_*.json')):
  data=json.loads(file.read_text(encoding='utf-8'));obsolete=set()
  for record in data['pages']:
   if record.get('reference_scale') and all(c.get('pixel_bbox') and c.get('method')=='source_reference_crop' for c in record['images']) and all(a.get('placements') for a in record['embedded_assets']):
    count+=1;continue
   source=(file.parent/record['source_page_pdf']).resolve()
   if not source.is_relative_to(folder.resolve()):raise ValueError('source path leaves unit')
   with pymupdf.open(source) as fresh:
    page=fresh[record['source_page_index']];scale=min(b.RENDER_SCALE,b.MAX_CROP_PIXELS/max(page.rect.width,page.rect.height));pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False);old_assets=record['embedded_assets'];placements=page.get_image_info(xrefs=True);used={im['xref'] for im in placements if im.get('xref')};record['embedded_assets']=[a for a in record['embedded_assets'] if a['xref'] in used]
    for a in record['embedded_assets']:a['placements']=[list(im['bbox']) for im in placements if im.get('xref')==a['xref']]
    old_files={a[k] for a in old_assets for k in ('file','mask_file','rgba_file') if a.get(k)};kept_files={a[k] for a in record['embedded_assets'] for k in ('file','mask_file','rgba_file') if a.get(k)};obsolete.update(old_files-kept_files)
    record['inline_images_preserved_in_source_pdf']=sum(not im.get('xref') for im in placements)
   refname=f"page_{record['pdf_page']:03d}_reference.png";ref=file.parent/refname;tmp=ref.with_suffix('.png.tmp');tmp.write_bytes(pix.tobytes('png'));os.replace(tmp,ref);canvas=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
   record['reference_image']=refname;record['reference_scale']=scale;record['reference_sha256']=b.digest_file(ref)
   for crop in record['images']:
    if Path(crop['file']).name!=crop['file']:raise ValueError('crop path leaves lesson')
    box=pymupdf.Rect(crop['bbox']);pb=[max(0,math.floor(box.x0*scale)),max(0,math.floor(box.y0*scale)),min(pix.width,math.ceil(box.x1*scale)),min(pix.height,math.ceil(box.y1*scale))];target=file.parent/crop['file'];temp=target.with_suffix('.png.tmp');canvas.crop(pb).save(temp,format='PNG');os.replace(temp,target);crop.update(pixel_bbox=pb,reference_image=refname,method='source_reference_crop',sha256=b.digest_file(target))
   count+=1
  data['images']=[image for page in data['pages'] for image in page['images']];temp=file.with_suffix('.json.tmp');temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(temp,file)
  for name in obsolete:
   candidate=(file.parent/name).resolve()
   if candidate.parent==file.parent.resolve() and candidate.name.startswith('page_') and ('_object_' in candidate.name or '_mask_' in candidate.name):
    candidate.unlink(missing_ok=True)
 return f'g{g}u{u}',count

def main():
 ap=argparse.ArgumentParser();ap.add_argument('output',type=Path);ap.add_argument('--workers',type=int,default=3);ap.add_argument('--watch-ocr',action='store_true');o=ap.parse_args();rp=o.output/'_report.json';r=json.loads(rp.read_text(encoding='utf-8'));submitted=set();done={};pending={}
 with ProcessPoolExecutor(max_workers=max(1,min(4,o.workers)),mp_context=get_context('spawn')) as pool:
  while len(done)<len(r):
   current=json.loads(rp.read_text(encoding='utf-8'))
   for k,v in current.items():
    if k in submitted or v['status']=='error':continue
    if o.watch_ocr and 'ocr' not in v:continue
    pending[pool.submit(work,(str(o.output),v['grade'],v['unit']))]=k;submitted.add(k)
   for f in [x for x in pending if x.done()]:
    pending.pop(f);k,n=f.result();done[k]=n;v=current[k];folder=o.output/f"grade{v['grade']}"/f"unit{v['unit']}";(folder/'reference_crop_validation_ready.json').write_text(json.dumps({'pages':n}),encoding='utf-8');print(k,n,'pages',flush=True)
   if len(done)<len(r):time.sleep(2)
 if o.watch_ocr:
  while not (o.output/'ocr_report.json').exists():time.sleep(2)
 current=json.loads(rp.read_text(encoding='utf-8'))
 for k in done:current[k]['reference_crops']=True
 temp=rp.with_suffix('.ref.tmp');temp.write_text(json.dumps(current,ensure_ascii=False,indent=1),encoding='utf-8');os.replace(temp,rp);print('REFERENCE CROP MIGRATION FINISHED',flush=True)
if __name__=='__main__':main()
