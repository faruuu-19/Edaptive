from pathlib import Path
import argparse,json,html,hashlib

def render(folder,template):
 paths=sorted(folder.glob('lesson_*.json'))
 if len(paths)!=1:raise ValueError('Expected one lesson JSON')
 source=paths[0];before=hashlib.sha256(source.read_bytes()).hexdigest();lesson=json.loads(source.read_text(encoding='utf-8'));slides=[]
 for p in lesson['pages']:
  entries=p.get('images',[])
  for n,entry in enumerate(entries or [None]):
   slides.append({'pdf_page':p['pdf_page'],'printed_page':p.get('printed_page'),'page_image_index':n+1 if entry else 0,'page_image_count':len(entries),'image':entry,'text':p.get('text',''),'source_text':p.get('source_text',''),'paragraphs':p.get('paragraphs',[]),'ocr_text':p.get('ocr_text'),'clean_ocr_text':p.get('clean_ocr_text'),'transcribed_text':p.get('transcribed_text'),'position_sorted_text':p.get('position_sorted_text'),'text_cleanup':p.get('text_cleanup',{}), 'warnings':p.get('warnings',[]),'reference':{'full_page':p.get('reference_image'),'pixel_bbox':(entry.get('pixel_bbox') or next((c.get('pixel_bbox') for c in p.get('reference_crops',[]) if c.get('file')==entry.get('reference_file')),None)) if entry else None}})
 payload={'title':lesson['lesson_title'],'grade':lesson['grade'],'unit':lesson['unit'],'lesson':lesson['lesson'],'slides':slides,'json_file':source.name,'json_sha256':before}
 markup=template.read_text(encoding='utf-8').replace('%%TITLE%%',html.escape(lesson['lesson_title'])).replace('%%JSON%%',html.escape(source.name)).replace('%%DATA%%',json.dumps(payload,ensure_ascii=False).replace('<','\\u003c'))
 (folder/'review.html').write_text(markup,encoding='utf-8')
 assert hashlib.sha256(source.read_bytes()).hexdigest()==before,'Input JSON changed'
 print('Wrote HTML only:',folder/'review.html');print('JSON unchanged. Saved image entries:',sum(len(p.get('images',[])) for p in lesson['pages']))
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('folder',type=Path);a.add_argument('--template',type=Path,default=Path(__file__).with_name('readonly_slideshow_template.html'));x=a.parse_args();render(x.folder,x.template)
