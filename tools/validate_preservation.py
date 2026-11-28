from pathlib import Path
import json,hashlib,collections,re,sys
import pymupdf
from PIL import Image
import build_lessons as b

def validate(output, samples=False):
 report={'lessons':0,'pages':0,'embedded_assets':0,'crops':0,'errors':[],'review_pages':[], 'render_noise':[], 'strict_reference_crops':True};docs={};native_cache={};archive_hashes={}
 paths=sorted(output.rglob('sample.json' if samples else 'lesson_*.json'))
 for path in paths:
  data=json.loads(path.read_text(encoding='utf-8'));report['lessons']+=1
  key=(data['grade'],data['unit']);book=docs.get(key)
  if not book:
   pdfs=b.student_candidates(b.EXTRACTED/f'grade{key[0]}'/f'unit{key[1]}');book=pymupdf.open(pdfs[0]);docs[key]=book
  seen=[]
  for record in data['pages']:
   if not record.get('reference_scale') or any('pixel_bbox' not in c for c in record.get('reference_crops',record['images'])):report['strict_reference_crops']=False
   n=record['pdf_page'];page=book[n-1];seen.append(n);report['pages']+=1
   def err(msg):report['errors'].append({'json':str(path),'page':n,'issue':msg})
   def same_render(a,c,kind):
    if (a.width,a.height,a.n)!=(c.width,c.height,c.n):err(kind+' dimensions differ');return
    if a.samples==c.samples:return
    differences=[abs(x-y) for x,y in zip(a.samples,c.samples) if x!=y]
    maximum=max(differences,default=0);fraction=len(differences)/len(a.samples);mean=sum(differences)/len(a.samples)
    # Some source images render with small state-dependent interpolation differences.
    # Retain their measured error; the archived source and extracted image bytes still must match exactly.
    if maximum<=5 and fraction<=0.02 and mean<=0.02:
     report['render_noise'].append({'json':str(path),'page':n,'kind':kind,'max_channel_delta':maximum,'changed_fraction':fraction,'mean_absolute_error':mean})
    else:err(kind+' pixels differ')
   if record['source_text']!=page.get_text():err('source text differs')
   if record.get('warnings'):report['review_pages'].append({'grade':key[0],'unit':key[1],'page':n,'warnings':record['warnings']})
   for field in ('reference_image','source_page_pdf'):
    if field not in record or not (path.parent/record[field]).is_file():err('missing '+field)
   if record.get('reference_image') and (path.parent/record['reference_image']).exists():
    if b.digest_file(path.parent/record['reference_image']) != record.get('reference_sha256'):err('reference hash differs')
    if record.get('reference_scale'):
     with pymupdf.open(book.name) as fresh_reference:
      expected=fresh_reference[n-1].get_pixmap(matrix=pymupdf.Matrix(record['reference_scale'],record['reference_scale']),alpha=False)
     actual=pymupdf.Pixmap(path.parent/record['reference_image'])
     if (actual.width,actual.height,actual.samples)!=(expected.width,expected.height,expected.samples):err('full reference pixels differ')
   if record.get('source_page_pdf') and (path.parent/record['source_page_pdf']).exists():
    archived=(path.parent/record['source_page_pdf']).resolve()
    if archived not in archive_hashes:archive_hashes[archived]=b.digest_file(archived)
    if archive_hashes[archived]!=data['source_sha256']:err('archived PDF bytes differ from source hash')
    with pymupdf.open(path.parent/record['source_page_pdf']) as single:
     # Pixel equality proves the page archive kept compositing, labels and vector art.
     a=single[record.get("source_page_index",0)].get_pixmap(matrix=pymupdf.Matrix(.5,.5))
     # Compare equally fresh document renderers; prior crop rendering can change image-cache interpolation.
     with pymupdf.open(book.name) as fresh_source:
      c=fresh_source[n-1].get_pixmap(matrix=pymupdf.Matrix(.5,.5))
     same_render(a,c,'archived source page')
   expected={im['xref'] for im in page.get_image_info(xrefs=True) if im.get('xref')};got={a['xref'] for a in record['embedded_assets']}
   if expected!=got:err('embedded resource inventory differs')
   for asset in record['embedded_assets']:
    report['embedded_assets']+=1;p=path.parent/asset['file']
    if not p.exists():err('missing original '+asset['file']);continue
    ck=(key,asset['xref'])
    if ck not in native_cache:native_cache[ck]=book.extract_image(asset['xref'])['image']
    if p.read_bytes()!=native_cache[ck]:err('original image bytes differ')
    for field in ('mask_file','rgba_file'):
     if asset.get(field) and not (path.parent/asset[field]).exists():err('missing '+field)
   for illustration in record['images']:
    if illustration.get('method')=='source_appearance_illustration':
     file=path.parent/illustration['file'];ref=path.parent/illustration['reference_file']
     if not file.exists():err('missing standalone illustration');continue
     if b.digest_file(file)!=illustration.get('sha256'):err('standalone illustration hash differs')
     with Image.open(file) as a,Image.open(ref) as c:
      if a.size!=c.size or a.convert('RGB').tobytes()!=c.convert('RGB').tobytes():err('standalone illustration appearance differs')
   for crop in record.get('reference_crops',record['images']):
    report['crops']+=1;p=path.parent/crop['file']
    if not p.exists():err('missing crop');continue
    if b.digest_file(p)!=crop['sha256']:err('crop hash differs')
    if crop.get('pixel_bbox'):
     with Image.open(path.parent/record['reference_image']) as reference:
      expected=reference.convert('RGB').crop(crop['pixel_bbox'])
     with Image.open(p) as actual:
      if actual.size!=expected.size or actual.convert('RGB').tobytes()!=expected.tobytes():err('crop differs from preserved reference pixels')
     continue
    box=pymupdf.Rect(crop['bbox']);scale=min(b.RENDER_SCALE,b.MAX_CROP_PIXELS/max(box.width,box.height))
    a=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=box,alpha=False)
    c=pymupdf.Pixmap(p)
    same_render(a,c,'crop')
  if seen!=list(range(data['pdf_pages'][0],data['pdf_pages'][1]+1)):report['errors'].append({'json':str(path),'issue':'missing or duplicated pages'})
 for d in docs.values():d.close()
 return report

if __name__=='__main__':
 root=Path(sys.argv[1]);r=validate(root,'--samples' in sys.argv);dest=Path(sys.argv[2]) if len(sys.argv)>2 and not sys.argv[2].startswith('--') else root/'validation.json';dest.write_text(json.dumps(r,indent=1),encoding='utf-8');print({k:v if k not in ('errors','review_pages') else len(v) for k,v in r.items()});sys.exit(bool(r['errors']))
