"""Conservative, auditable source-text cleanup. No lesson IDs or subject-specific exceptions."""
from collections import Counter,defaultdict
import re,math,copy

VERSION='margin-cleanup-1'
SECTION=re.compile(r'^(?:glossary|index|credits|image credits|photo credits|illustration and photo credits|acknowledg(?:e)?ments|appendix(?:\s+.*)?|about the (?:author|authors|illustrator|illustrators))$',re.I)
NUM=re.compile(r'^(?:page\s+)?(\d{1,4})$',re.I)
def norm(s):return re.sub(r'\s+',' ',s).strip().casefold()
def titlekey(s):return re.sub(r'[^\w]+','',s.casefold())
def rect_area(a):return max(0,a[2]-a[0])*max(0,a[3]-a[1])
def intersect(a,b):return rect_area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
def covers(a,b,fraction=.8):return intersect(a,b)>=fraction*max(.001,rect_area(a))

class CleanupPolicy:
 def __init__(self,pages,body_size=14,first_titles=None):
  self.pages={p['index']:p for p in pages};self.body_size=body_size;self.first_titles=first_titles or {};self.number_models={};self.running={};self._cache={}
  candidates=defaultdict(lambda:defaultdict(set));free_candidates=defaultdict(lambda:defaultdict(set))
  for i,p in self.pages.items():
   for line in p['lines']:
    slot=self.number_slot(p,line);m=NUM.fullmatch(norm(line['text']))
    if slot is not None and m:
     off=i-int(m.group(1));candidates[slot][off].add(i)
     if not self.in_figure(p,line['bbox']):free_candidates[slot][off].add(i)
  for slot,offsets in candidates.items():
   ranked=sorted(offsets.items(),key=lambda x:len(x[1]),reverse=True)
   off,support=ranked[0];total=len(set().union(*offsets.values()))
   if len(support)>=3 and len(support)>=.6*total:self.number_models[slot]={'offset':off,'support_pages':sorted(i+1 for i in support),'unobscured_support_pages':sorted(i+1 for i in free_candidates[slot][off])}
  observed=defaultdict(set)
  for i,p in self.pages.items():
   for line in p['lines']:
    if self.page_number(i,line) or self.protected_title(i,line) or self.in_figure(p,line['bbox']):continue
    key=self.running_key(p,line)
    if key is not None:observed[key].add(i)
  threshold=max(3,math.ceil(.3*len(pages)))
  self.running={k:sorted(i+1 for i in v) for k,v in observed.items() if len(v)>=threshold}
 def protected_title(self,i,line):
  title=self.first_titles.get(i);text=titlekey(line['text'])
  return bool(title and len(text)>=3 and text in titlekey(title))
 def in_figure(self,p,box):
  return any(rect_area(g)<.8*p['width']*p['height'] and max(g[2]-g[0],g[3]-g[1])>=.2*min(p['width'],p['height']) and covers(box,g) for g in p.get('figures',[]))
 def number_slot(self,p,line):
  x0,y0,x1,y1=line['bbox'];w,h=p['width'],p['height'];cx=(x0+x1)/2/w
  side='top' if y1<=.065*h else ('bottom' if y0>=.94*h else None)
  if not side or not line.get('horizontal',True) or line.get('size',self.body_size)>1.25*self.body_size:return None
  column='left' if cx<.16 else ('right' if cx>.84 else ('center' if .4<cx<.6 else None))
  if not column:return None
  return (side,column,round(((y0+y1)/2/h)/.025),round(line.get('size',0),1))
 def page_number(self,i,line):
  p=self.pages[i];m=NUM.fullmatch(norm(line['text']));slot=self.number_slot(p,line)
  if not m or slot not in self.number_models:return None
  model=self.number_models[slot]
  if self.in_figure(p,line['bbox']) and len(model['unobscured_support_pages'])<3:return None
  if i-int(m.group(1))!=model['offset']:return None
  return {'expected_printed_page':i-model['offset'],'support_pages':model['support_pages'],'margin':slot[0]}
 def running_key(self,p,line):
  if not line.get('horizontal',True) or line.get('size',self.body_size)>.9*self.body_size:return None
  x0,y0,x1,y1=line['bbox'];w,h=p['width'],p['height']
  side='header' if y1<=.075*h else ('footer' if y0>=.925*h else None)
  if not side or not norm(line['text']) or NUM.fullmatch(norm(line['text'])):return None
  return (side,norm(line['text']),round(x0/w/.03),round((y0+y1)/2/h/.025),round(line.get('size',0),1))
 def filter_lines(self,i):
  if i in self._cache:return copy.deepcopy(self._cache[i])
  p=self.pages[i];kept=[];removed=[]
  for n,line in enumerate(p['lines']):
   reason=None;evidence={};number=self.page_number(i,line)
   if number:reason='page_number';evidence=number
   key=self.running_key(p,line)
   if reason is None and key in self.running and not self.protected_title(i,line) and not self.in_figure(p,line['bbox']):
    reason='running_'+key[0];evidence={'support_pages':self.running[key],'normalized_text':key[1]}
   if reason is None and any(line['text']==x['text'] and covers(line['bbox'],x['bbox'],.85) and covers(x['bbox'],line['bbox'],.85) for x in kept):
    reason='duplicate_overprint';evidence={'retained_same_text_at_same_position':True}
   if reason:removed.append({'source_line_index':n,'text':line['text'],'bbox':list(line['bbox']),'reason':reason,'evidence':evidence,'origin':'native'})
   else:kept.append(copy.deepcopy(line))
  self._cache[i]=(kept,removed);return copy.deepcopy((kept,removed))
 def filter_ocr(self,i,rows,derotate=None):
  removed_native=[x for x in self.filter_lines(i)[1] if x['reason']!='duplicate_overprint'];kept=[];removed=[]
  for n,row in enumerate(rows):
   box=derotate(row['bbox']) if derotate else row['bbox']
   match=next((x for x in removed_native if covers(box,[x['bbox'][0]-3,x['bbox'][1]-3,x['bbox'][2]+3,x['bbox'][3]+3],.8)),None)
   if match:removed.append({'source_line_index':n,'text':row['text'],'bbox':row['bbox'],'reason':match['reason'],'evidence':{'confirmed_native_region':match['bbox']},'origin':'ocr'});continue
   fake={'text':row['text'],'bbox':box,'size':0,'horizontal':True};slot=self.number_slot(self.pages[i],fake);number=NUM.fullmatch(norm(row['text']))
   model=next((m for k,m in self.number_models.items() if slot is not None and k[:3]==slot[:3] and number and i-int(number.group(1))==m['offset'] and (not self.in_figure(self.pages[i],box) or len(m['unobscured_support_pages'])>=3)),None)
   if model:removed.append({'source_line_index':n,'text':row['text'],'bbox':row['bbox'],'reason':'page_number','evidence':{'expected_printed_page':i-model['offset'],'support_pages':model['support_pages'],'ocr_only_on_this_page':True},'origin':'ocr'});continue
   kept.append(copy.deepcopy(row))
  return kept,removed


def credits_page(lines,height,chapter_start=False):
 if chapter_start:return False
 texts=[norm(x['text']) for x in lines];publisher=any(re.fullmatch(r'cksci[\W_]*|core knowledge (?:science|curriculum series)[\W_]*',x) for x in texts)
 markers={'series editor-in-chief','subject matter expert','editorial director','editorial directors','illustration and photo credits','creative commons licensing'}
 actual={x for x in texts if x in markers}
 return (publisher and bool(actual)) or (len(actual)>=2 and any(norm(x['text']) in actual and x['bbox'][1]<.2*height for x in lines))


def reference_section_page(lines,height,chapter_start=False):
 if chapter_start:return None
 headings=[norm(x['text']) for x in lines if x['bbox'][1]<.2*height]
 definitions=sum(bool(re.match(r"^.{1,80},\s*(?:n|v|adj|adv|pron|prep)\.",x['text'],re.I)) for x in lines)
 letters=sum(bool(re.fullmatch(r'[A-Z]',x['text'].strip())) for x in lines)
 if 'glossary' in headings and definitions>=3 and letters>=2:return 'Glossary'
 index_entries=sum(bool(re.match(r'^\D.{1,70}\s+\d+(?:[ ,–-]+\d+)*$',x['text'])) for x in lines)
 if 'index' in headings and index_entries>=5 and letters>=2:return 'Index'
 return None


def section_intervals(book,toc,extras,chapter_starts):
 """Known non-lesson TOC entries and publisher credits. Never match words inside prose."""
 starts={i for _,_,i in chapter_starts};boundaries=[]
 for _,title,printed in toc:
  idx,_=book.idx_of_printed(printed)
  if idx is not None:boundaries.append((idx,title,'lesson'))
 for title,printed in extras:
  if not SECTION.fullmatch(title.strip()):continue
  idx,how=book.idx_of_printed(printed)
  if idx is not None and idx not in starts and 0<=idx<len(book):boundaries.append((idx,title,'toc_nonlesson'))
 last_start=max(starts,default=0)
 for i in range(last_start+1,len(book)):
  if credits_page(book.lines(i),book.size(i)[1],i in starts):boundaries.append((i,'Publisher credits','credits_structure'))
  reference=reference_section_page(book.lines(i),book.size(i)[1],i in starts)
  if reference:boundaries.append((i,reference,'reference_section_structure'))
 boundaries=sorted(set(boundaries));result=[]
 for n,(idx,title,kind) in enumerate(boundaries):
  if kind=='lesson':continue
  following=[v[0] for v in boundaries[n+1:] if v[0]>idx]
  end=min(following)-1 if following else len(book)-1
  result.append({'title':title,'start_index':idx,'end_index':end,'reason':kind,'pdf_pages':[idx+1,end+1]})
 return result
