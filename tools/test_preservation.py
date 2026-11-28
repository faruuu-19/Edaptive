import unittest,tempfile,pathlib,zipfile,io
import pymupdf
import importlib.util
import types
from PIL import Image
from PIL import ImageDraw, ImageFont
import build_lessons as b

class PreservationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def book(self,doc):
  p=self.root/'input.pdf';doc.save(p);doc.close();return b.Book(p)
 def test_toc_does_not_become_opener(self):
  d=pymupdf.open();p=d.new_page();p.insert_text((40,40),'Table of Contents');p.insert_text((40,60),'Chapter 1 Habitats . . . . . . 1');p=d.new_page();p.insert_text((40,40),'CHAPTER');p.insert_text((45,70),'1');p.insert_text((40,120),'Habitats');p.insert_text((40,800),'1')
  bk=self.book(d);title,toc,extras,last=b.find_toc(bk);self.assertEqual(last,0);self.assertEqual(b.detect_openers(bk,last),{1:1})
 def test_text_and_number_preserved(self):
  d=pymupdf.open();p=d.new_page();p.insert_text((40,80),'Water at 25 C. Figure 1: 1/2 + 3 = 3.5');bk=self.book(d)
  data,flags=b.build_lesson(bk,1,'Water',0,0,11,set(),{'grade':1,'unit':1,'unit_title':'Test','pdf':'input.pdf','sha256':'test'},self.root,False)
  self.assertIn('25',data['pages'][0]['source_text']);self.assertIn('3.5',data['pages'][0]['source_text']);self.assertEqual(data['pages'][0]['source_text'],bk.doc[0].get_text())
 def test_native_bytes_and_alpha_preserved(self):
  im=Image.new('RGBA',(140,140),(255,0,0,128));buf=io.BytesIO();im.save(buf,format='PNG')
  d=pymupdf.open();p=d.new_page();p.insert_image(pymupdf.Rect(40,100,220,280),stream=buf.getvalue());p.insert_text((80,160),'Diagram label');bk=self.book(d)
  pictures,assets=b.render_pictures(bk,0,self.root,False);self.assertEqual(len(assets),1);asset=assets[0]
  self.assertEqual((self.root/asset['file']).read_bytes(),bk.doc.extract_image(asset['xref'])['image']);self.assertTrue((self.root/asset['rgba_file']).exists());self.assertTrue(pictures[0]['contains_text']);self.assertIn('Diagram label',bk.doc[0].get_text())
 def test_rotated_source_page(self):
  d=pymupdf.open();p=d.new_page();p.insert_text((40,80),'Rotation is preserved');p.set_rotation(90);bk=self.book(d)
  data,flags=b.build_lesson(bk,1,'Rotation',0,0,11,set(),{'grade':1,'unit':1,'unit_title':'Test','pdf':'input.pdf','sha256':'test'},self.root,True)
  self.assertEqual(data['pages'][0]['rotation'],90);self.assertTrue((self.root/data['pages'][0]['source_page_pdf']).exists())
 def test_cmyk_image_with_soft_mask(self):
  im=Image.new('CMYK',(140,140),(255,0,0,0));buf=io.BytesIO();im.save(buf,format='JPEG');mask=Image.new('L',(140,140),128);mb=io.BytesIO();mask.save(mb,format='PNG')
  d=pymupdf.open();p=d.new_page();p.insert_image(pymupdf.Rect(40,100,220,280),stream=buf.getvalue(),mask=mb.getvalue());bk=self.book(d)
  pictures,assets=b.render_pictures(bk,0,self.root,False);self.assertTrue(assets[0]['rgba_file']);self.assertTrue((self.root/assets[0]['rgba_file']).exists())
 @unittest.skipUnless(importlib.util.find_spec('rapidocr_onnxruntime'), 'optional OCR runtime is not active')
 def test_real_ocr_transcribes_image_lettering(self):
  im=Image.new('RGB',(1000,250),'white');draw=ImageDraw.Draw(im);font=ImageFont.truetype('arial.ttf',50);draw.text((45,70),'Plants need water.',font=font,fill='black');buf=io.BytesIO();im.save(buf,format='PNG')
  d=pymupdf.open();p=d.new_page(width=600,height=400);p.insert_image(pymupdf.Rect(20,80,580,220),stream=buf.getvalue());bk=self.book(d);record={'warnings':[]};b.enrich_ocr(record,bk.doc[0],[])
  self.assertIn('Plants',record['ocr_text']);self.assertIn('water',record['ocr_text']);self.assertTrue(record['ocr_additions']);self.assertTrue(record['warnings'])
 def test_picture_only_page_is_flagged(self):
  d=pymupdf.open();p=d.new_page();p.draw_rect(pymupdf.Rect(30,50,300,300),fill=(0,1,0));bk=self.book(d)
  data,flags=b.build_lesson(bk,1,'Test',0,0,11,set(),{'grade':1,'unit':1,'unit_title':'Test','pdf':'input.pdf','sha256':'test'},self.root,True)
  self.assertTrue(data['review_required']);self.assertTrue(data['pages'][0]['reference_image']);self.assertTrue(data['pages'][0]['source_page_pdf'])
 def test_zip_traversal_skipped(self):
  z=self.root/'test.zip'
  with zipfile.ZipFile(z,'w') as f:f.writestr('../escape.txt','bad');f.writestr('folder/student.pdf','ok')
  notes=[];b.extract(z,self.root/'out',notes);self.assertFalse((self.root/'escape.txt').exists());self.assertTrue(notes)
 def test_same_size_stale_extraction_is_replaced(self):
  z=self.root/'test.zip';dest=self.root/'out';dest.mkdir();(dest/'student.pdf').write_bytes(b'old')
  with zipfile.ZipFile(z,'w') as f:f.writestr('student.pdf',b'new')
  b.extract(z,dest,[]);self.assertEqual((dest/'student.pdf').read_bytes(),b'new')
 def test_whole_document_is_archived_byte_for_byte(self):
  d=pymupdf.open();p=d.new_page();p.insert_text((40,80),'Keep document-level rendering settings');bk=self.book(d)
  data,flags=b.build_lesson(bk,1,'Test',0,0,11,set(),{'grade':1,'unit':1,'unit_title':'Test','pdf':'input.pdf','sha256':b.digest_file(bk.path)},self.root,True)
  archived=self.root/data['pages'][0]['source_page_pdf'];self.assertEqual(archived.read_bytes(),bk.path.read_bytes())
 def test_unknown_structure_fails_explicitly(self):
  d=pymupdf.open();d.new_page();bk=self.book(d)
  with self.assertRaises(b.UnitError):b.resolve_chapters(bk,[],{},[])
 def test_badge_is_not_page_number(self):
  d=pymupdf.open();p=d.new_page();p.insert_text((40,40),'CHAPTER');p.insert_text((45,70),'7',fontsize=30);p.insert_text((560,800),'18');bk=self.book(d)
  self.assertEqual(bk.printed(0),18)
 def test_rotated_image_crop_keeps_geometry(self):
  im=Image.new('RGB',(150,100),'blue');buf=io.BytesIO();im.save(buf,format='PNG')
  d=pymupdf.open();p=d.new_page(width=400,height=600);r=pymupdf.Rect(30,100,180,200);p.insert_image(r,stream=buf.getvalue());p.set_rotation(90);bk=self.book(d)
  pictures,assets=b.render_pictures(bk,0,self.root,False)
  self.assertTrue(pictures);expected=r*bk.doc[0].rotation_matrix
  self.assertEqual(list(expected),pictures[0]['bbox'])
  actual=pymupdf.Pixmap(self.root/pictures[0]['file']);source=bk.doc[0].get_pixmap(matrix=pymupdf.Matrix(2,2),clip=expected,alpha=False)
  self.assertEqual(actual.samples,source.samples)
 def test_unused_resource_is_not_a_page_illustration(self):
  def stream(color):
   buf=io.BytesIO();Image.new('RGB',(140,140),color).save(buf,format='PNG');return buf.getvalue()
  d=pymupdf.open();p=d.new_page();p.insert_image(pymupdf.Rect(40,100,200,260),stream=stream('red'));q=d.new_page();ghost=q.insert_image(pymupdf.Rect(40,100,200,260),stream=stream('blue'));p=d[0];resource=int(d.xref_get_key(p.xref,'Resources')[1].split()[0]);d.xref_set_key(resource,'XObject/Ghost',f'{ghost} 0 R');bk=self.book(d)
  self.assertEqual(len(bk.doc[0].get_images()),2);pictures,assets=b.render_pictures(bk,0,self.root,False);self.assertEqual(len(assets),1);self.assertNotEqual(assets[0]['xref'],ghost)
 def test_missing_archive_is_a_reported_unit_error(self):
  opts=types.SimpleNamespace(check=True,no_images=True,pdf=None,ranges=None,no_ocr=True,ocr_all=False)
  result=b.process_unit(1,1,self.root/'missing.zip',opts)
  self.assertEqual(result['status'],'error');self.assertIn('FileNotFoundError',result['error'])
 def test_failed_swap_keeps_old_generation(self):
  old=self.root/'unit';old.mkdir();(old/'keep').write_text('old');staged=self.root/'missing';notes=[]
  self.assertFalse(b.swap_in(staged,old,notes));self.assertEqual((old/'keep').read_text(),'old')

if __name__=='__main__':unittest.main(verbosity=2)
