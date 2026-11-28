import unittest
from text_cleanup import CleanupPolicy,credits_page,SECTION,section_intervals,reference_section_page

def line(text,box,size=14):return {'text':text,'bbox':box,'size':size,'horizontal':True,'font':'Body','block':0,'block_lines':1,'heavy':False}
def pages():
 return [{'index':i,'width':500,'height':700,'figures':[], 'lines':[line('Science Reader',[30,15,150,25],10),line('Habitat changes',[30,65,260,85],20),line('There are 12 animals at 25 degrees.',[30,150,350,170]),line(str(i+1),[25,670,40,680],10)]} for i in range(6)]

class CleanupTests(unittest.TestCase):
 def test_verified_page_numbers_and_running_headers_removed(self):
  p=CleanupPolicy(pages(),14,{0:'Habitat changes'});kept,removed=p.filter_lines(2)
  self.assertEqual({r['reason'] for r in removed},{'page_number','running_header'});self.assertIn('Habitat changes',[x['text'] for x in kept]);self.assertIn('There are 12 animals at 25 degrees.',[x['text'] for x in kept])
 def test_numbers_in_body_and_questions_are_kept(self):
  ps=pages();ps[2]['lines'] += [line('3',[25,300,35,314],10),line('1. What happens at 25 C?',[30,660,280,680],10),line('25 C',[440,670,480,680],10)]
  kept,_=CleanupPolicy(ps).filter_lines(2);self.assertTrue({'3','1. What happens at 25 C?','25 C'}<={x['text'] for x in kept})
 def test_diagram_number_at_margin_not_removed(self):
  ps=pages()
  for i,p in enumerate(ps):p['lines'].append(line(str(i+1),[245,670,255,680],10));p['figures']=[[150,400,380,690]]
  kept,removed=CleanupPolicy(ps).filter_lines(2);self.assertTrue(any(x['text']=='3' and x['bbox'][0]==245 for x in kept));self.assertTrue(any(x['text']=='3' and x['bbox'][0]==25 for x in removed))
 def test_folio_can_be_slightly_larger_than_body(self):
  ps=pages()
  for p in ps:p['lines'][-1]['size']=15
  self.assertTrue(any(x['reason']=='page_number' for x in CleanupPolicy(ps,14).filter_lines(2)[1]))
 def test_confirmed_folio_can_overlap_a_photo(self):
  ps=pages();ps[2]['figures']=[[0,400,200,695]]
  self.assertTrue(any(x['reason']=='page_number' for x in CleanupPolicy(ps).filter_lines(2)[1]))
 def test_corner_diagram_sequence_does_not_become_folios(self):
  ps=pages()
  for i,p in enumerate(ps):p['lines'].append(line(str(i+1),[460,670,475,680],10));p['figures']=[[350,400,490,695]]
  kept,removed=CleanupPolicy(ps).filter_lines(2);self.assertTrue(any(x['text']=='3' and x['bbox'][0]==460 for x in kept));self.assertTrue(any(x['text']=='3' and x['bbox'][0]==25 for x in removed))
 def test_repeated_body_content_not_a_header(self):
  ps=pages()
  for p in ps:p['lines'].append(line('Science Reader',[30,250,150,260],10))
  kept,_=CleanupPolicy(ps).filter_lines(2);self.assertTrue(any(x['text']=='Science Reader' and x['bbox'][1]==250 for x in kept))
 def test_small_actual_lesson_title_is_kept(self):
  ps=pages();p=CleanupPolicy(ps,14,{0:'Science Reader'});kept,removed=p.filter_lines(0);self.assertIn('Science Reader',[x['text'] for x in kept]);self.assertNotIn('Science Reader',[x['text'] for x in removed])
 def test_large_section_heading_not_removed(self):
  ps=pages()
  for p in ps:p['lines'].append(line('Living things',[30,12,280,32],22))
  kept,_=CleanupPolicy(ps).filter_lines(0);self.assertIn('Living things',[x['text'] for x in kept])
 def test_single_number_not_enough_sequence_evidence(self):
  ps=pages()[:1];kept,removed=CleanupPolicy(ps).filter_lines(0);self.assertIn('1',[x['text'] for x in kept]);self.assertFalse(removed)
 def test_overprint_logged_but_repeated_different_positions_kept(self):
  ps=pages();ps[2]['lines'] += [line('Habitat changes',[30,65,260,85],20),line('Habitat changes',[30,400,260,420],20)]
  kept,removed=CleanupPolicy(ps).filter_lines(2);self.assertEqual(sum(x['text']=='Habitat changes' for x in kept),2);self.assertTrue(any(x['reason']=='duplicate_overprint' for x in removed))
 def test_ocr_footer_filtered_without_changing_input(self):
  p=CleanupPolicy(pages());rows=[{'text':'l','bbox':[25,670,40,680],'confidence':.8},{'text':'12 animals','bbox':[30,150,150,170],'confidence':.99}];kept,removed=p.filter_ocr(0,rows);self.assertEqual([x['text'] for x in kept],['12 animals']);self.assertEqual(rows[0]['text'],'l');self.assertEqual(removed[0]['reason'],'page_number')
 def test_ocr_only_folio_uses_sequence_on_other_pages(self):
  ps=pages();ps[2]['lines']=[x for x in ps[2]['lines'] if x['text']!='3'];p=CleanupPolicy(ps)
  kept,removed=p.filter_ocr(2,[{'text':'3','bbox':[25,671,40,680],'confidence':.99},{'text':'3','bbox':[25,250,40,264],'confidence':.99}]);self.assertEqual(len(removed),1);self.assertEqual(len(kept),1);self.assertEqual(kept[0]['bbox'][1],250)
 def test_body_mentions_of_credits_not_excluded(self):
  self.assertFalse(credits_page([line('We spoke to the Editorial Director about habitats.',[30,30,470,50])],700));self.assertFalse(credits_page([line('Subject Matter Expert',[30,30,300,60],20)],700))
 def test_structural_credits_recognised(self):
  self.assertTrue(credits_page([line('CKSci',[200,300,260,320]),line('Editorial Director',[200,350,350,365])],700))
 def test_nonlesson_toc_interval_does_not_remove_next_lesson(self):
  class FakeBook:
   def __len__(self):return 6
   def idx_of_printed(self,n):return n-1,'printed'
   def lines(self,i):return [line('Normal science lesson',[30,50,300,70])]
   def size(self,i):return 500,700
  sections=section_intervals(FakeBook(),[(1,'Habitats',1),(2,'Change',4)],[('Glossary',3),('Activity',5)],[(1,'Habitats',0),(2,'Change',3)])
  self.assertEqual(len(sections),1);self.assertEqual(sections[0]['pdf_pages'],[3,3])
 def test_normal_extractor_uses_shared_policy(self):
  import tempfile,pathlib,pymupdf
  import build_lessons as b
  with tempfile.TemporaryDirectory() as tmp:
   source=pathlib.Path(tmp)/'source.pdf';doc=pymupdf.open()
   for i in range(6):
    p=doc.new_page(width=500,height=700);p.insert_text((30,25),'Science Reader',fontsize=10);p.insert_text((30,80),'Habitats',fontsize=24);p.insert_text((30,180),'There are 12 animals at 25 C.',fontsize=14);p.insert_text((300,500),'3',fontsize=14);p.insert_text((25,680),str(i+1),fontsize=15)
   doc.save(source);doc.close();book=b.Book(source);policy=b.make_cleanup_policy(book,list(range(6)),14,{0:'Habitats'});ctx={'grade':1,'unit':1,'unit_title':'Test','pdf':source.name,'sha256':b.digest_file(source),'cleanup_policy':policy,'ocr':False}
   data,flags=b.build_lesson(book,1,'Habitats',2,2,14,set(),ctx,pathlib.Path(tmp),False);page=data['pages'][0]
   self.assertIn('12 animals at 25 C.',page['text']);self.assertNotIn('Science Reader',page['text']);self.assertIn('Science Reader',page['source_text']);self.assertTrue(any(x['text']=='3' and x['bbox'][1]<600 for x in page['cleaned_text_blocks']));self.assertTrue(any(x['reason']=='page_number' for x in page['text_cleanup']['removed']));book.doc.close()
 def test_glossary_heading_and_definition_layout(self):
  lines=[line('Glossary',[30,20,150,50],24),line('A',[30,70,40,85]),line('atom, n. a unit',[30,90,200,105]),line('B',[30,120,40,135]),line('bird, n. an animal',[30,140,200,155]),line('balance, n. a tool',[30,180,200,195])]
  self.assertEqual(reference_section_page(lines,700),'Glossary');self.assertIsNone(reference_section_page(lines,700,True))
 def test_glossary_instruction_is_not_dictionary_section(self):
  self.assertIsNone(reference_section_page([line('Glossary',[30,20,150,50],20),line('Use the glossary when reading.',[30,90,350,105])],700))
 def test_glossary_keyword_in_sentence_not_a_section(self):
  self.assertIsNone(SECTION.fullmatch('Use the glossary to find the meaning.'));self.assertIsNotNone(SECTION.fullmatch('Glossary'))

if __name__=='__main__':unittest.main(verbosity=2)
