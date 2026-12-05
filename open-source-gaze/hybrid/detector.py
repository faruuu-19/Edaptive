"""Already-trained binary glasses classifier from FrameFind (MIT).

Preprocessing follows training/glasses/preprocess.py, copyright 2026 Jorge
Mora. License: weights/BINARY_GLASSES_LICENSE.txt. No fitting occurs here.
"""
from pathlib import Path
import cv2
import numpy as np
import onnxruntime as ort

EYE_REGION_IDX=[33,133,159,145,158,153,144,163,7,246,
                362,263,386,374,385,380,373,390,249,466,
                70,63,105,66,107,336,296,334,293,300,168,6,197,195]


def blob(image,landmarks):
    points=np.asarray(landmarks,dtype=np.float32)
    if points.ndim!=2 or points.shape[0]<=max(EYE_REGION_IDX) or points.shape[1]!=2:
        raise ValueError('Eye-region landmarks required; do not classify background')
    pts=points[EYE_REGION_IDX]
    if not np.all(np.isfinite(pts)):raise ValueError('Invalid landmarks')
    low,high=pts.min(axis=0),pts.max(axis=0)
    side=float(np.max(high-low))*1.25
    if side<8:raise ValueError('Eye region too small')
    center=(low+high)/2
    h,w=image.shape[:2]
    x0,y0=int(max(0,center[0]-side/2)),int(max(0,center[1]-side/2))
    x1,y1=int(min(w,center[0]+side/2)),int(min(h,center[1]+side/2))
    if x1<=x0 or y1<=y0:raise ValueError('Eye crop does not overlap frame')
    rgb=cv2.cvtColor(image[y0:y1,x0:x1],cv2.COLOR_BGR2RGB)
    roi=cv2.resize(rgb,(112,112),interpolation=cv2.INTER_AREA).astype(np.float32)/255.
    roi=(roi-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)
    return np.transpose(roi,(2,0,1))[None]


def sigmoid(logit):
    if not np.isfinite(logit):return None
    return float(1./(1.+np.exp(-np.clip(logit,-80,80))))


class GlassesDetector:
    def __init__(self):
        options=ort.SessionOptions();options.intra_op_num_threads=2
        path=Path(__file__).resolve().parent/'weights/glasses_binary.onnx'
        self.session=ort.InferenceSession(str(path),sess_options=options,providers=['CPUExecutionProvider'])
        self.input=self.session.get_inputs()[0].name

    def predict(self,image,landmarks):
        output=self.session.run(None,{self.input:blob(image,landmarks)})[0].reshape(-1)
        if len(output)!=1:return None
        return sigmoid(float(output[0]))
