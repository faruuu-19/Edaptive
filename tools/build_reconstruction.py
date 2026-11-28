from pathlib import Path
import json,re,argparse,html,shutil,hashlib,math
import pymupdf
from PIL import Image

def area(r):return max(0,r[2]-r[0])*max(0,r[3]-r[1])
def iou(a,b):
 inter=area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]);return inter/max(1,area(a)+area(b)-inter)
def build(folder,template):
 path=folder/'lesson_04.json'
 if not path.exists():
  files=list(folder.glob('lesson_*.json'))
  if len(files)!=1:raise ValueError('Expected one lesson JSON')
  path=files[0]
 d=json.loads(path.read_text(encoding='utf-8'));slides=[]
 original=json.loads((folder/'before_reconstruction_backup.json').read_text(encoding='utf-8')) if (folder/'before_reconstruction_backup.json').exists() else d
 original_pages={p['pdf_page']:p for p in original['pages']}
 for page in d['pages']:
  paragraphs=[];notes=[]
  for ix,p in enumerate(page.get('paragraphs',[])):
   old=original_pages[page['pdf_page']].get('paragraphs',[])
   p={**(old[ix] if ix<len(old) else {}),**p}
   text=p['text']
   if p['type']=='note' and p.get('bbox',[0,0,0,0])[3]>.9*page['height'] and page.get('printed_page') is not None:
    text=re.sub(r'\s+'+str(page['printed_page'])+r'\s*$','',text)
   item={**p,'text':text}
   (notes if p['type']=='note' else paragraphs).append(item)
  # Reconstruction uses native image objects, not chapter banners or full-page screenshots.
  page.setdefault('reference_crops',page['images'])
  pictures=[]
  for asset in page.get('embedded_assets',[]):
   for box in asset.get('placements',[]):
    if area(box)<.012*page['width']*page['height']:continue
    matches=sorted(page['reference_crops'],key=lambda c:iou(box,c['bbox']),reverse=True)
    if not matches or iou(box,matches[0]['bbox'])<.9:
     raise ValueError(f'No verified source-region match for {asset["file"]}')
    pictures.append((box,asset,matches[0]))
  # Keep pictures arranged across a row in left-to-right order.
  pictures.sort(key=lambda p:(round(p[0][1]/15),p[0][0]))
  illustration_files={}
  source_pdf=(folder/page['source_page_pdf']).resolve()
  with pymupdf.open(source_pdf) as source:
   original_page=source[page.get('source_page_index',page['pdf_page']-1)]
   scale=page.get('reference_scale',2.0)
   pix=original_page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
   rotation=original_page.rotation_matrix
  canvas=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
  for box,asset,ref in pictures:
   name=f"illustration_{page['pdf_page']:03d}_{asset['xref']}.png"
   r=pymupdf.Rect(box)*rotation
   pixels=[max(0,math.floor(r.x0*scale)),max(0,math.floor(r.y0*scale)),min(pix.width,math.ceil(r.x1*scale)),min(pix.height,math.ceil(r.y1*scale))]
   canvas.crop(pixels).save(folder/name)
   illustration_files[asset['xref']]=name
  page['images']=[{'file':illustration_files[a['xref']],'pdf_page':page['pdf_page'],'printed_page':page.get('printed_page'),'bbox':box,'method':'source_appearance_illustration','xref':a['xref'],'original_asset_file':a.get('rgba_file') or a['file'],'sha256':hashlib.sha256((folder/illustration_files[a['xref']]).read_bytes()).hexdigest(),'reference_file':r['file'],'reference_bbox':r['bbox'],'source_reference_image':page['reference_image']} for box,a,r in pictures]
  caption=notes[-1]['text'] if notes and pictures else ''
  support=notes[:-1] if caption else notes
  for j,(box,asset,reference) in enumerate(pictures):
   slides.append({'id':len(slides)+1,'pdf_page':page['pdf_page'],'printed_page':page.get('printed_page'),
    'page_image_index':j+1,'page_image_count':len(pictures),'text_scope':'page','paragraphs':paragraphs,'support_notes':support,'caption':caption,
    'image':{'file':illustration_files[asset['xref']],'method':'source_appearance_illustration','original_asset_file':asset.get('rgba_file') or asset['file'],'xref':asset['xref']},
    'reference':{'file':reference['file'],'bbox':reference['bbox'],'full_page':page['reference_image'],'pixel_bbox':reference.get('pixel_bbox')},
    'provenance':'Text is associated by source page; the image and reference are matched by source placement.'})
  page.setdefault('position_sorted_text',page['text'])
  page['paragraphs']=paragraphs+notes
  page['display_text']='\n\n'.join(([d['lesson_title']] if page is d['pages'][0] else [])+[p['text'] for p in paragraphs+notes])
  page['text']=page['display_text']
  page['text_representation']='reconstructed body paragraphs followed by notes; raw source preserved separately'
 if not slides:raise ValueError('No image slides; needs vector/layered illustration review')
 d['images']=[im for p in d['pages'] for im in p['images']]
 d['paragraphs']=[{'pdf_page':p['pdf_page'],**para} for p in d['pages'] for para in p['paragraphs']]
 d['text']='\n\n'.join(p['text'] for p in d['paragraphs'])
 d['reconstruction']={'schema_version':'1.0','kind':'image_slideshow','text_source':'paragraphs; raw extraction remains unchanged','slides':slides}
 backup=folder/'before_reconstruction_backup.json'
 if not backup.exists():shutil.copyfile(path,backup)
 path.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
 payload={'title':d['lesson_title'],'grade':d['grade'],'unit':d['unit'],'lesson':d['lesson'],'slides':d['reconstruction']['slides']}
 data=json.dumps(payload,ensure_ascii=False).replace('<','\\u003c')
 doc=template.read_text(encoding='utf-8').replace('%%TITLE%%',html.escape(d['lesson_title'])).replace('%%DATA%%',data).replace('%%JSON%%',html.escape(path.name))
 (folder/'review.html').write_text(doc,encoding='utf-8')
 for s in slides:
  assert (folder/s['image']['file']).exists() and (folder/s['reference']['file']).exists()
 print('Built',len(slides),'image slides from JSON:',folder/'review.html')
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('folder',type=Path);a.add_argument('--template',type=Path,default=Path(__file__).with_name('slideshow_template.html'));o=a.parse_args();build(o.folder,o.template)
