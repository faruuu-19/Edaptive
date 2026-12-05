"""Live adapter for the actual released 2017 full-face network.

Uses MediaPipe six-point landmarks instead of original OpenFace. Camera
intrinsics are approximated unless a measured calibration is provided.
This is not an untouched/full reproduction of the authors' application.
"""
import time
from types import SimpleNamespace
from pathlib import Path
import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
from benchmark import AuthorsExtractor,normalization,gaze_vector,PROJECT,ROOT


def empty():
    return SimpleNamespace(bboxes=np.empty((0,4)),yaw=np.empty(0),pitch=np.empty(0),
                           landmarks=np.empty((0,5,2)),scores=np.empty(0))


class AuthorsLive:
    def __init__(self):
        self.network=AuthorsExtractor()
        options=vision.FaceLandmarkerOptions(
            base_options=python.BaseOptions(model_asset_path=str(PROJECT/'face_landmarker.task')),
            running_mode=vision.RunningMode.VIDEO,num_faces=1)
        self.landmarker=vision.FaceLandmarker.create_from_options(options)
        storage=cv2.FileStorage(str(ROOT/'authors/GazeApp/content/face_model.yml'),cv2.FILE_STORAGE_READ)
        self.face_model=storage.getNode('face_model').mat().T.astype(np.float64)
        storage.release()
        self.timestamp=0
        self.status='Camera parameters estimated; personal screen calibration required'
        self.camera=None

    def step(self,frame):
        h,w=frame.shape[:2]
        # Do not borrow calibration from a different laptop or dataset subject.
        focal=1.2*w
        camera=np.array([[focal,0,w/2],[0,focal,h/2],[0,0,1]],dtype=np.float64)
        distortion=np.zeros(5,dtype=np.float64)
        self.timestamp=max(self.timestamp+1,time.monotonic_ns()//1_000_000)
        rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
        result=self.landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=rgb),self.timestamp)
        if not result.face_landmarks:
            self.status='No face detected'
            return empty()
        landmarks=result.face_landmarks[0]
        def point(i):return np.array([landmarks[i].x*w,landmarks[i].y*h],dtype=np.float64)
        for outer,inner,top,bottom in [(33,133,159,145),(362,263,386,374)]:
            width=np.linalg.norm(point(inner)-point(outer))
            if width<8 or np.linalg.norm(point(bottom)-point(top))/width<.075:
                self.status='Eyes closed / eye landmarks uncertain'
                return empty()
        # Same eye-corner / mouth-corner ordering as authors' OpenFace indices
        # [36,39,42,45,48,54], and their supplied six-point 3D face template.
        points=np.array([point(i) for i in [33,133,362,263,61,291]])
        ok,rvec,tvec=cv2.solvePnP(self.face_model,points,camera,distortion,flags=cv2.SOLVEPNP_EPNP)
        if not ok:
            self.status='Head pose could not be fitted';return empty()
        ok,rvec,tvec=cv2.solvePnP(self.face_model,points,camera,distortion,rvec,tvec,True,cv2.SOLVEPNP_ITERATIVE)
        projected=cv2.projectPoints(self.face_model,rvec,tvec,camera,distortion)[0].reshape(-1,2)
        residual=float(np.mean(np.linalg.norm(projected-points,axis=1)))
        if not ok or not np.isfinite(residual) or residual>max(8.,.08*np.linalg.norm(points[3]-points[0])) or not 100<tvec[2,0]<3000:
            self.status='Head pose uncertain - face the camera';return empty()
        rotation=cv2.Rodrigues(rvec)[0]
        center=np.mean((rotation@self.face_model.T+tvec).T,axis=0)
        values=np.zeros(26);values[14:17]=rvec.reshape(3);values[20:23]=center
        patch,conversion=normalization(frame,{'values':values},{'camera':camera,'distortion':distortion})
        self.network.net.setInput(cv2.dnn.blobFromImage(patch,1.,(448,448),swapRB=False,crop=False))
        angles=self.network.net.forward('fc8_gaze').reshape(-1)[:2].astype(float)
        if not np.all(np.isfinite(angles)):
            self.status='Neural gaze estimate unavailable';return empty()
        direction=np.linalg.solve(conversion,gaze_vector(angles))
        direction/=np.linalg.norm(direction)
        pitch=np.arcsin(np.clip(-direction[1],-1,1))
        yaw=np.arctan2(-direction[0],-direction[2])
        xy=np.array([[v.x*w,v.y*h] for v in landmarks[:468]])
        x1,y1=np.maximum(xy.min(axis=0),0);x2,y2=np.minimum(xy.max(axis=0),[w-1,h-1])
        self.status=f'Authors network | estimated camera | pose-fit residual {residual:.1f}px'
        return SimpleNamespace(bboxes=np.array([[x1,y1,x2,y2]]),yaw=np.array([yaw]),pitch=np.array([pitch]),
                               landmarks=np.zeros((1,5,2)),scores=np.array([1.]))

    def close(self):self.landmarker.close()
