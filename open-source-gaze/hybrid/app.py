"""One camera, explicit glasses routing, separate per-route calibration.

Glasses -> existing MediaPipe tracker. No glasses -> authors' original-model
adapter. This router does not establish either branch's gaze accuracy.
"""
import json
import sys
import time
from pathlib import Path
from datetime import datetime,timezone
import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
from detector import GlassesDetector
from routing import RoutePolicy

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]/'tracker'
sys.path.insert(0,str(PROJECT))
sys.path.insert(0,str(HERE.parents[1]/'gaze-evaluation'))
from gaze_tracker import Tracker,calibrate,CalibrationAborted,screen_size,text
from gaze_math import head_angles
from attention_logic import GazeState


class RouteChanged(Exception):pass


class Replay:
    frame=None
    def read(self):return self.frame is not None,self.frame
    def release(self):pass


class SharedLandmarks:
    result=None
    def detect_for_video(self,image,timestamp):return self.result
    def close(self):pass


class Controller:
    def __init__(self):
        self.cap=cv2.VideoCapture(0,cv2.CAP_DSHOW)
        if not self.cap.isOpened():raise RuntimeError('Close the other gaze preview; camera 0 is unavailable.')
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,640);self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
        self.face=vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=python.BaseOptions(model_asset_path=str(PROJECT/'face_landmarker.task')),
            running_mode=vision.RunningMode.VIDEO,num_faces=1,output_facial_transformation_matrixes=True))
        self.detector=GlassesDetector();self.policy=RoutePolicy()
        self.ours=Tracker.__new__(Tracker)
        self.ours.cap=Replay();self.ours.landmarker=SharedLandmarks();self.ours.timestamp=0
        self.authors=None;self.timestamp=0;self.frame=np.zeros((480,640,3),np.uint8)
        self.status='Detecting glasses';self.glasses=None;self.box=None
        self.calibrating_generation=None;self.last_generation=0
        sessions=HERE/'sessions';sessions.mkdir(exist_ok=True)
        self.log=sessions/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.jsonl')

    def record(self,event,**values):
        with self.log.open('a',encoding='utf-8') as out:
            out.write(json.dumps({'time_utc':datetime.now(timezone.utc).isoformat(),'event':event,**values})+'\n')

    def load_active(self):
        if self.policy.active=='authors' and self.authors is None:
            from live_authors_backend import AuthorsLive
            self.authors=AuthorsLive()

    def read(self):
        ok,raw=self.cap.read();self.box=None
        if not ok:
            self.policy.observe(time.monotonic(),face=False)
            self.status='Camera frame missing';return self.frame,None
        self.frame=raw
        mirror=cv2.flip(raw,1)
        self.timestamp=max(self.timestamp+1,time.monotonic_ns()//1_000_000)
        result=self.face.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,
            data=cv2.cvtColor(mirror,cv2.COLOR_BGR2RGB)),self.timestamp)
        found=bool(result.face_landmarks)
        frontal=True;self.glasses=None
        if found:
            h,w=raw.shape[:2]
            xy=np.array([[p.x*w,p.y*h] for p in result.face_landmarks[0][:468]])
            low,high=xy.min(axis=0),xy.max(axis=0)
            # Landmarks are on mirrored input, attribute crop on original BGR.
            self.box=np.array([w-1-high[0],low[1],w-1-low[0],high[1]])
            if result.facial_transformation_matrixes:
                angles=head_angles(result.facial_transformation_matrixes[0])
                frontal=bool(abs(angles[0])<30 and abs(angles[1])<30)
            if frontal:
                original_points=np.column_stack([w-1-np.array([p.x*w for p in result.face_landmarks[0]]),
                                                  np.array([p.y*h for p in result.face_landmarks[0]])])
                try:self.glasses=self.detector.predict(raw,original_points)
                except ValueError:pass
        active,ready=self.policy.observe(time.monotonic(),self.glasses,face=found,frontal=frontal)
        if self.policy.generation!=self.last_generation:
            self.last_generation=self.policy.generation
            self.record('route_invalidated_calibration',route=active,mode=self.policy.mode,
                        glasses_score=self.glasses,generation=self.policy.generation)
        if self.calibrating_generation is not None and self.policy.generation!=self.calibrating_generation:
            raise RouteChanged('Glasses route changed during calibration')
        if not ready:
            self.status=self.policy.message;return raw,None
        if active=='mediapipe':
            self.ours.cap.frame=raw;self.ours.landmarker.result=result
            _,features=self.ours.read()  # exact deployed iris/head feature code
            self.status='Glasses -> MediaPipe | '+self.ours.status
            return raw,features
        if self.authors is None:
            self.status='No glasses -> authors model | SPACE: load and calibrate'
            return raw,None
        prediction=self.authors.step(raw)
        if not len(prediction.bboxes):
            self.status='Authors model | '+self.authors.status;return raw,None
        yaw,pitch=np.degrees([float(prediction.yaw[0]),float(prediction.pitch[0])])
        self.status='No glasses -> authors model | neural gaze available'
        return raw,np.array([yaw,pitch,0.,0.])

    def close(self):
        self.cap.release();self.face.close()
        if self.authors is not None:self.authors.close()


def main():
    cv2.setNumThreads(4)
    width,height=screen_size()
    win='Hybrid gaze | A: auto | G: glasses | N: no glasses | SPACE: calibrate | Q: quit'
    controller=None;calibration=None;calibration_generation=None
    state=GazeState();point=None;history=[];previous=None

    def window():
        cv2.namedWindow(win,cv2.WINDOW_NORMAL)
        cv2.setWindowProperty(win,cv2.WND_PROP_FULLSCREEN,cv2.WINDOW_FULLSCREEN)

    try:
        window()
        loading=np.full((height,width,3),30,np.uint8)
        text(loading,'Starting glasses detector...', (35,100),1.)
        cv2.imshow(win,loading);cv2.waitKey(1)
        controller=Controller()
        while True:
            frame,features=controller.read();now=time.monotonic()
            active=controller.policy.active
            if calibration_generation!=controller.policy.generation:
                calibration=None;point=None;history=[];previous=None;state=GazeState()
            canvas=np.full((height,width,3),30,np.uint8)
            route={'mediapipe':'OUR MEDIAPIPE TRACKER (glasses)',
                   'authors':'AUTHORS MODEL (no glasses)',None:'WAITING FOR STABLE GLASSES DETECTION'}[active]
            if not controller.policy.ready:
                route='DETECTION UNCERTAIN - ROUTE NOT READY'
            text(canvas,route,(35,45),.9)
            score='unknown' if controller.glasses is None else f'{controller.glasses:.3f}'
            text(canvas,f'Mode: {controller.policy.mode} | pretrained glasses classifier: {score}',(35,85),.6)
            text(canvas,'A: auto | G: force glasses | N: force no glasses | SPACE / R: calibrate | Q: quit',(35,120),.58)
            color=(60,200,240)
            if calibration is None:
                prompt=('Route ready. Press SPACE to calibrate gaze.' if controller.policy.ready
                        else 'Waiting for stable detection. SPACE is disabled; G / N can override.')
                text(canvas,prompt,(35,160),.65,color)
                pw=min(width-80,int((height-340)*4/3));ph=int(pw*3/4)
                x=(width-pw)//2;y=195
                canvas[y:y+ph,x:x+pw]=cv2.resize(frame,(pw,ph))
            else:
                if features is None:
                    point=None;history=[];previous=None
                else:
                    if previous is None or now-previous>.75:history=[]
                    current=calibration(features)
                    if state.away_since is not None and np.all(np.isfinite(current)) and np.all(current>=-.10) and np.all(current<=1.10):
                        history=[];point=None
                    history.append(features);history=history[-3:]
                    predicted=calibration(np.median(history,axis=0))
                    if np.all(np.isfinite(predicted)) and np.max(np.abs(predicted))<=3:
                        alpha=1 if point is None or previous is None else 1-np.exp(-(now-previous)/.10)
                        point=predicted if point is None else point+alpha*(predicted-point)
                    else:point=None
                    previous=now
                label,detail,kind=state.update(now,point,controller.status)
                heading={'screen':'ON SCREEN','brief':'OFF SCREEN','away':'OFF SCREEN - SUSTAINED','unknown':label}[kind]
                colors={'screen':(80,230,100),'brief':(40,180,255),'away':(70,70,250),'unknown':(60,210,240)}
                color=colors[kind]
                text(canvas,heading,(35,175),1.,color)
                text(canvas,detail,(35,210),.58)
                left,top,right,bottom=60,270,width-60,height-250
                cv2.rectangle(canvas,(left,top),(right,bottom),(150,150,150),2)
                if point is not None:
                    x=int(np.clip(left+point[0]*(right-left),left-20,right+20))
                    y=int(np.clip(top+point[1]*(bottom-top),top-20,bottom+20))
                    cv2.circle(canvas,(x,y),13,color,-1,cv2.LINE_AA)
                canvas[height-210:height-30,35:275]=cv2.resize(frame,(240,180))
                text(canvas,f'Calibration check: median {calibration.median_error:.3f}, p90 {calibration.p90_error:.3f} screen units',
                     (300,height-125),.55)
            text(canvas,controller.status,(300 if calibration else 35,height-75),.57,color)
            text(canvas,'Routing is experimental. Each branch needs its own validated calibration.',(300 if calibration else 35,height-35),.55)
            cv2.imshow(win,canvas)
            key=cv2.waitKey(1)&255
            if key in (27,ord('q')) or cv2.getWindowProperty(win,cv2.WND_PROP_VISIBLE)<1:break
            if key in (ord('a'),ord('g'),ord('n')):
                controller.policy.manual({ord('a'):'auto',ord('g'):'glasses',ord('n'):'no_glasses'}[key])
                calibration=None;point=None;history=[];previous=None
            if key in (ord(' '),ord('r')) and controller.policy.ready:
                generation=controller.policy.generation
                loading=np.full((height,width,3),30,np.uint8)
                text(loading,'Preparing selected tracker...', (35,100),1.)
                text(loading,'Calibration will open next. Follow its instructions.',(35,145),.65)
                cv2.imshow(win,loading);cv2.waitKey(1)
                controller.load_active()
                cv2.destroyWindow(win)
                controller.calibrating_generation=generation
                try:
                    calibration=calibrate(controller)
                    calibration_generation=generation
                    state=GazeState(edge_error=calibration.edge_error)
                    controller.record('calibration_accepted',route=controller.policy.active,
                        glasses_mode=controller.policy.mode,median_error=calibration.median_error,
                        p90_error=calibration.p90_error)
                    print('Hybrid calibration accepted:',controller.policy.active,calibration.median_error,flush=True)
                except RouteChanged:
                    calibration=None;calibration_generation=None
                    print('Glasses state changed. Calibration stopped; select the new route.',flush=True)
                finally:
                    controller.calibrating_generation=None
                history=[];point=None;previous=None
                window()
    except CalibrationAborted:
        print('Hybrid closed.',flush=True)
    finally:
        if controller is not None:controller.close()
        cv2.destroyAllWindows()


if __name__=='__main__':main()
