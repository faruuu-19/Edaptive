"""Auditable MPIIFaceGaze pilot. See protocol.json before interpreting scores."""
import argparse
import contextlib
import csv
import hashlib
import importlib.metadata
import io
import json
import platform
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
from scipy.io import loadmat
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

ROOT=Path(__file__).resolve().parent
PROJECT=ROOT.parent/'tracker'
sys.path.insert(0,str(PROJECT))
from gaze_tracker import Tracker
from gaze_math import select_model
from attention_logic import GazeState


def dump(path,data):
    path.write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf-8')


class ReplayCapture:
    image=None
    def read(self):return self.image is not None,self.image
    def release(self):pass


class ImageLandmarkerAdapter:
    """Use independent inference, never temporal state between shuffled images."""
    def __init__(self):
        self.model=vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=python.BaseOptions(model_asset_path=str(PROJECT/'face_landmarker.task')),
            running_mode=vision.RunningMode.IMAGE,num_faces=1,output_facial_transformation_matrixes=True))
    def detect_for_video(self,image,timestamp):return self.model.detect(image)
    def close(self):self.model.close()


class OurExtractor:
    def __init__(self):
        # Invoke the deployed feature extractor itself; no webcam opened.
        self.tracker=Tracker.__new__(Tracker)
        self.tracker.cap=ReplayCapture()
        self.tracker.landmarker=ImageLandmarkerAdapter()
        self.tracker.timestamp=0
    def extract(self,image):
        self.tracker.cap.image=image
        _,features=self.tracker.read()
        return features,self.tracker.status
    def close(self):self.tracker.close()


class DSPP:
    """Exact inference equation from authors' dspp_layer.cpp (no training)."""
    def __init__(self,params,blobs):pass
    def getMemoryShapes(self,inputs):return [inputs[1]]
    def forward(self,inputs):return [inputs[1]*inputs[0]]


def deploy_definition():
    source=(ROOT/'authors'/'alexnet_face.prototxt').read_text()
    result=['name: "Gaze_ATT"\ninput: "data"\ninput_shape { dim: 1 dim: 3 dim: 448 dim: 448 }\n']
    position=0
    while True:
        match=re.search(r'\blayer\s*\{',source[position:])
        if match is None:break
        start=position+match.start();cur=position+match.end();depth=1
        while depth:
            if source[cur]=='{':depth+=1
            elif source[cur]=='}':depth-=1
            cur+=1
        block=source[start:cur]
        if not re.search(r'type:\s*"MemoryData"',block):result.append(block)
        position=cur
    dest=ROOT/'authors'/'alexnet_face_opencv.prototxt'
    dest.write_text('\n'.join(result),encoding='utf-8')
    return dest


def normalization(image,row,cal):
    # Same 960px focal length, 300mm normalized distance, and 448px crop
    # as GazeApp/headposeestimator.cpp::get_normalized_face_patch.
    rotation=cv2.Rodrigues(row['values'][14:17])[0]
    center=row['values'][20:23]
    distance=np.linalg.norm(center)
    forward=center/distance
    down=np.cross(forward,rotation[:,0]);down/=np.linalg.norm(down)
    right=np.cross(down,forward);right/=np.linalg.norm(right)
    axes=np.stack([right,down,forward])
    conversion=np.diag([1.,1.,300./distance])@axes
    new_camera=np.array([[960.,0,224],[0,960.,224],[0,0,1.]])
    warp=new_camera@conversion@np.linalg.inv(cal['camera'])
    undistorted=cv2.undistort(image,cal['camera'],cal['distortion'])
    patch=cv2.warpPerspective(undistorted,warp,(448,448))
    return patch,conversion


def gaze_vector(angles):
    theta,phi=angles
    return np.array([-np.cos(theta)*np.sin(phi),-np.sin(theta),-np.cos(theta)*np.cos(phi)])


def screen_projection(origin,direction,cal):
    rotation=cal['screen_rotation'];translation=cal['screen_translation']
    normal=rotation[:,2]
    divisor=float(np.dot(normal,direction))
    if abs(divisor)<1e-8:return None
    distance=float(np.dot(normal,translation-origin)/divisor)
    if distance<=0:return None
    location=rotation.T@(origin+distance*direction-translation)
    return location[:2]/cal['size_mm']


class AuthorsExtractor:
    def __init__(self):
        cv2.dnn_registerLayer('DSPP',DSPP)
        self.net=cv2.dnn.readNetFromCaffe(str(deploy_definition()),str(ROOT/'authors'/'face_patch.caffemodel'))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.net.enableFusion(False)  # custom spatial-weight layer must remain explicit
    def extract(self,image,row,cal):
        patch,conversion=normalization(image,row,cal)
        # Original MemoryData has no mean subtraction, scaling, or RGB swap.
        blob=cv2.dnn.blobFromImage(patch,1.,(448,448),swapRB=False,crop=False)
        self.net.setInput(blob)
        angles=self.net.forward('fc8_gaze').reshape(-1)[:2].astype(float)
        if len(angles)!=2 or not np.all(np.isfinite(angles)):
            raise RuntimeError('Authors network produced invalid gaze angles')
        camera_gaze=np.linalg.solve(conversion,gaze_vector(angles))
        camera_gaze/=np.linalg.norm(camera_gaze)
        origin=row['values'][20:23]
        truth=row['values'][23:26]-origin;truth/=np.linalg.norm(truth)
        angular=float(np.degrees(np.arccos(np.clip(np.dot(camera_gaze,truth),-1.,1.))))
        projected=screen_projection(origin,camera_gaze,cal)
        return np.r_[angles,0.,0.],projected,angular


def calibration(z,subject):
    base=f'MPIIFaceGaze/{subject}/Calibration/'
    camera=loadmat(io.BytesIO(z.read(base+'Camera.mat')))
    monitor=loadmat(io.BytesIO(z.read(base+'monitorPose.mat')))
    size=loadmat(io.BytesIO(z.read(base+'screenSize.mat')))
    scalar=lambda key:float(np.asarray(size[key]).squeeze())
    return {'camera':camera['cameraMatrix'],'distortion':camera['distCoeffs'],
            'screen_rotation':cv2.Rodrigues(monitor.get('rvects',monitor.get('rvecs')))[0],
            'screen_translation':monitor['tvecs'].reshape(3),
            'size_pixels':np.array([scalar('width_pixel'),scalar('height_pixel')]),
            'size_mm':np.array([scalar('width_mm'),scalar('height_mm')])}


def load_rows(z,subject,cal):
    rows=[]
    for line in z.read(f'MPIIFaceGaze/{subject}/{subject}.txt').decode().splitlines():
        parts=line.split()
        if len(parts)!=28:raise ValueError(f'Unexpected annotation length {len(parts)}')
        values=np.array([float(v) for v in parts[1:-1]])
        rows.append({'subject':subject,'path':parts[0],'day':parts[0].split('/')[0],
                     'values':values,'target':values[:2]/cal['size_pixels']})
    return rows


def split_rows(rows,subject):
    days=Counter(r['day'] for r in rows)
    day=sorted(days,key=lambda d:(-days[d],d))[0]
    rows=[r for r in rows if r['day']==day]
    rng=np.random.default_rng(20261205+int(subject[1:]))
    order=rng.permutation(len(rows));rows=[rows[i] for i in order]
    if len(rows)<80:return [],day,'Too few samples for disjoint calibration, validation and test'
    pool=rows[:48];validation=rows[48:64];test=rows[64:128]
    for role,items in [('calibration_pool',pool),('validation',validation),('test',test)]:
        for r in items:r['role']=role
    return pool+validation+test,day,None


def choose_calibration(rows):
    pool=[r for r in rows if r['role']=='calibration_pool' and r['ours'] is not None and r['authors'] is not None]
    grid=[(x,y) for y in [.06,.3533,.6467,.94] for x in [.06,.3533,.6467,.94]]
    selected=[]
    for target in grid:
        if not pool:break
        index=min(range(len(pool)),key=lambda i:np.linalg.norm(pool[i]['target']-target))
        selected.append(pool.pop(index))
    for row in selected:row['role']='calibration'
    return selected


def numbers(values):
    values=np.asarray(values,float)
    values=values[np.isfinite(values)]
    if not len(values):return {'count':0,'mean':None,'median':None,'p90':None}
    return {'count':len(values),'mean':float(np.mean(values)),'median':float(np.median(values)),
            'p90':float(np.percentile(values,90))}


def evaluate_group(rows,method,cal):
    selected=[r for r in rows if r['role']=='calibration']
    validation=[r for r in rows if r['role']=='validation']
    test=[r for r in rows if r['role']=='test']
    def present(r):return r[method] is not None
    valid_cal=[r for r in selected if present(r)]
    result={'method':method,'calibration_valid':len(valid_cal),'calibration_requested':16,
            'calibration_pool_valid':sum(r['role'] in ('calibration','calibration_pool') and present(r) for r in rows),
            'test_requested':len(test),'test_features_valid':sum(map(present,test)),
            'accepted':False,'validation_error':None,'failure':None}
    model=None
    # Partial calibration isn't silently replaced using validation/test images.
    if len(valid_cal)==16:
        log=io.StringIO()
        with contextlib.redirect_stdout(log):
            model=select_model([r[method] for r in valid_cal],[r['target'] for r in valid_cal])
        result['model_selection_log']=log.getvalue()
    else:result['failure']='Missing calibration features'
    residuals=[]
    if model is not None:
        for row in validation:
            if present(row):residuals.append(model(row[method])-row['target'])
        result['validation_error']=numbers([np.linalg.norm(r) for r in residuals])
        stats=result['validation_error']
        if len(residuals)==len(validation) and stats['median']<=.18 and stats['p90']<=.30:
            result['accepted']=True
        else:result['failure']='Independent validation failed or missing validation features'
    elif result['failure'] is None:result['failure']='Calibration cross-validation rejected mapping'
    edge_error=tuple(np.percentile(np.abs(residuals),90,axis=0)) if result['accepted'] else (0.,0.)
    records=[]
    for row in test:
        prediction=None;category='unknown'
        if result['accepted'] and present(row):
            prediction=model(row[method])
            if not np.all(np.isfinite(prediction)) or np.max(np.abs(prediction))>3:
                prediction=None  # same extrapolation guard as the live monitor
        if prediction is not None:
            # Independent still images have no meaningful away duration.
            category=GazeState(edge_error=edge_error).update(0,prediction)[2]
        delta=prediction-row['target'] if prediction is not None else None
        record={'subject':row['subject'],'day':row['day'],'image':row['path'],'method':method,
                'target_x':float(row['target'][0]),'target_y':float(row['target'][1]),
                'predicted_x':float(prediction[0]) if prediction is not None else None,
                'predicted_y':float(prediction[1]) if prediction is not None else None,
                'error_normalized':float(np.linalg.norm(delta)) if delta is not None else None,
                'error_mm':float(np.linalg.norm(delta*cal['size_mm'])) if delta is not None else None,
                'status':category,'features_available':present(row),'calibration_accepted':result['accepted'],
                'latency_ms':row[method+'_ms']}
        # A single off-screen image would be CHECKING GAZE due to debounce.
        # Count spatial false-away without claiming a timed alert was emitted.
        record['spatial_false_away']=bool(prediction is not None and
            not (-.10-edge_error[0]<=prediction[0]<=1.10+edge_error[0] and
                 -.10-edge_error[1]<=prediction[1]<=1.10+edge_error[1]))
        if record['spatial_false_away']:
            record['status']='offscreen_spatial'  # no timed event claim on shuffled images
        records.append(record)
    result['position_error']=numbers([r['error_normalized'] for r in records if r['error_normalized'] is not None])
    result['position_error_mm']=numbers([r['error_mm'] for r in records if r['error_mm'] is not None])
    result['unknown_test_samples']=sum(r['status']=='unknown' for r in records)
    result['spatial_false_away_samples']=sum(r['spatial_false_away'] for r in records)
    return result,records


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--subjects',nargs='*')
    parser.add_argument('--smoke',action='store_true');args=parser.parse_args()
    cv2.setNumThreads(4)
    results_dir=ROOT/'results';results_dir.mkdir(exist_ok=True)
    protocol=json.loads((ROOT/'protocol.json').read_text())
    dump(results_dir/'protocol_used.json',protocol)
    dump(results_dir/'environment.json',{'python':sys.version,'platform':platform.platform(),
         'packages':{d.metadata['Name']:d.version for d in importlib.metadata.distributions() if d.metadata['Name']},
         'opencv_threads':cv2.getNumThreads()})
    authors=AuthorsExtractor();ours=OurExtractor()
    all_results=[];all_records=[];all_cache=[];splits=[];raw_angles=[];raw_screen=[]
    try:
        with zipfile.ZipFile(ROOT/'downloads'/'MPIIFaceGaze.zip') as z:
            subjects=args.subjects or [f'p{i:02d}' for i in range(15)]
            for subject in subjects:
                cal=calibration(z,subject)
                rows,day,error=split_rows(load_rows(z,subject,cal),subject)
                if error:
                    all_results.append({'subject':subject,'day':day,'failure':error});continue
                if args.smoke:rows=rows[:1]
                print(f'{subject}/{day}: extracting both methods on {len(rows)} fixed images',flush=True)
                for index,row in enumerate(rows):
                    payload=z.read(f'MPIIFaceGaze/{subject}/{row["path"]}')
                    image=cv2.imdecode(np.frombuffer(payload,np.uint8),cv2.IMREAD_COLOR)
                    if image is None:raise RuntimeError(f'Cannot decode {subject}/{row["path"]}')
                    # Verify geometry using target annotations, not model output.
                    gold=screen_projection(row['values'][20:23],row['values'][23:26]-row['values'][20:23],cal)
                    if gold is None or np.linalg.norm(gold-row['target'])>.01:
                        raise RuntimeError(f'Camera/screen geometry failed label consistency: {gold} vs {row["target"]}')
                    start=time.perf_counter();f,status=ours.extract(image)
                    row['ours_ms']=(time.perf_counter()-start)*1000;row['ours']=f
                    start=time.perf_counter()
                    a,projection,angular=authors.extract(image,row,cal)
                    row['authors_ms']=(time.perf_counter()-start)*1000;row['authors']=a
                    if row['role']=='test':
                        raw_angles.append(angular)
                        if projection is not None:raw_screen.append(float(np.linalg.norm(projection-row['target'])))
                    all_cache.append({'subject':subject,'image':row['path'],'role':row['role'],
                         'ours':f.tolist() if f is not None else None,'ours_status':status,
                         'authors':a.tolist(),'authors_raw_screen':projection.tolist() if projection is not None else None,
                         'authors_raw_angular_error':angular,'ours_ms':row['ours_ms'],'authors_ms':row['authors_ms']})
                    if (index+1)%24==0 or args.smoke:
                        print(f'{subject}: {index+1}/{len(rows)}; ours {status}; author angle error {angular:.2f} deg',flush=True)
                if args.smoke:
                    dump(results_dir/'smoke_result.json',all_cache);return
                choose_calibration(rows)
                roles={r['path']:r['role'] for r in rows}
                for cached in all_cache:
                    if cached['subject']==subject:cached['role']=roles[cached['image']]
                for row in rows:
                    splits.append({'subject':subject,'image':row['path'],'role':row['role']})
                for method in ('ours','authors'):
                    summary,records=evaluate_group(rows,method,cal)
                    summary.update(subject=subject,day=day)
                    all_results.append(summary);all_records.extend(records)
                    print(f'{subject} {method}: accepted={summary["accepted"]}; {summary["failure"]}; test valid={summary["test_features_valid"]}/{summary["test_requested"]}',flush=True)
                dump(results_dir/'feature_cache.json',all_cache)
                dump(results_dir/'splits.json',splits)
                dump(results_dir/'participant_results.json',all_results)
    finally:ours.close()
    summary={'protocol':protocol,'participants':all_results,'aggregate':{},
             'authors_raw_angular_error_degrees':numbers(raw_angles),
             'authors_raw_screen_error':numbers(raw_screen),
             'source_hashes':{n:hashlib.sha256((PROJECT/n).read_bytes()).hexdigest()
                              for n in ['gaze_tracker.py','gaze_math.py','attention_logic.py']}}
    for method in ('ours','authors'):
        entries=[r for r in all_records if r['method']==method]
        groups=[r for r in all_results if r.get('method')==method]
        n=len(entries)
        summary['aggregate'][method]={
            'test_samples':n,'feature_coverage':sum(r['features_available'] for r in entries)/n if n else None,
            'calibrations_accepted':sum(r['accepted'] for r in groups),'calibrations_attempted':len(groups),
            'prediction_coverage':sum(r['predicted_x'] is not None for r in entries)/n if n else None,
            'screen_position_error_normalized':numbers([r['error_normalized'] for r in entries if r['error_normalized'] is not None]),
            'screen_position_error_mm':numbers([r['error_mm'] for r in entries if r['error_mm'] is not None]),
            'latency_ms':numbers([r['latency_ms'] for r in entries]),
            'unknown_fraction_all_tests':sum(r['status']=='unknown' for r in entries)/n if n else None,
            'spatial_false_away_fraction_all_tests':sum(r['spatial_false_away'] for r in entries)/n if n else None}
    # Conditional error on different accepted groups is not a paired comparison.
    lookup={(r['subject'],r['image'],r['method']):r for r in all_records}
    paired=[]
    for row in all_records:
        if row['method']!='ours' or row['error_normalized'] is None:continue
        other=lookup.get((row['subject'],row['image'],'authors'))
        if other is not None and other['error_normalized'] is not None:paired.append((row,other))
    summary['paired_complete_case']={'samples':len(paired),'participants':len({a['subject'] for a,b in paired}),
         'ours_error':numbers([a['error_normalized'] for a,b in paired]),
         'authors_error':numbers([b['error_normalized'] for a,b in paired]),
         'mean_ours_minus_authors':float(np.mean([a['error_normalized']-b['error_normalized'] for a,b in paired])) if paired else None,
         'interpretation':'Same held-out image IDs with both calibrations accepted and both features present; pretrained authors model has MPIIGaze training overlap.'}
    dump(results_dir/'summary.json',summary)
    if all_records:
        with (results_dir/'test_predictions.csv').open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=list(all_records[0]));writer.writeheader();writer.writerows(all_records)
    print(json.dumps(summary['aggregate'],indent=2),flush=True)


if __name__=='__main__':main()
