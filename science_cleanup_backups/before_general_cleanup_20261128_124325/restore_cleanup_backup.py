"""Verify/restore the pre-cleanup snapshot. Images and original PDFs are never touched."""
from pathlib import Path
import argparse,json,hashlib,shutil,os

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser();p.add_argument('backup',type=Path);p.add_argument('--root',type=Path,default=Path(r'C:/FYP/curriculum'));p.add_argument('--apply',action='store_true');a=p.parse_args();rows=json.loads((a.backup/'manifest.json').read_text(encoding='utf-8-sig'));pairs=[]
 for row in rows:
  rel=Path(row['path']);source=(a.backup/rel).resolve();target=(a.root/rel).resolve()
  if not source.is_relative_to(a.backup.resolve()) or not target.is_relative_to(a.root.resolve()):raise SystemExit('Unsafe manifest path')
  if sha(source)!=row['sha256'].lower():raise SystemExit(f'Backup integrity failed: {rel}')
  pairs.append((source,target))
 print('Verified',len(pairs),'backup files')
 if not a.apply:print('No changes made. Add --apply to restore.');return
 for source,target in pairs:
  target.parent.mkdir(parents=True,exist_ok=True);temp=target.with_suffix(target.suffix+'.restore.tmp');shutil.copyfile(source,temp);os.replace(temp,target)
 print('Restored the previous JSONs, scripts, viewers and reports. Original PDFs/images were not changed.')
if __name__=='__main__':main()
