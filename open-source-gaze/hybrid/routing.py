"""Glasses routing is separate from gaze and cannot certify gaze accuracy."""
import math


class RoutePolicy:
    def __init__(self,hold=1.5,min_samples=3,grace=2.):
        self.hold,self.min_samples=hold,min_samples
        self.grace=grace;self.confirmed_at=None;self.conflict=False
        self.active=None;self.mode='auto';self.ready=False;self.generation=0
        self.candidate=None;self.since=None;self.samples=0;self.last=None
        self.message='Detecting glasses'

    def manual(self,mode):
        if mode not in ('auto','glasses','no_glasses'):raise ValueError(mode)
        if mode!=self.mode:
            self.generation+=1;self.ready=False
            self.candidate=None;self.since=None;self.samples=0
            self.confirmed_at=None;self.conflict=False
        self.mode=mode
        if mode!='auto':
            route='mediapipe' if mode=='glasses' else 'authors'
            if route!=self.active:self.active=route;self.generation+=1
            self.message='Manual route; calibration required'

    def observe(self,now,glasses=None,face=True,frontal=True):
        if self.last is not None and now-self.last>1.2:
            self.candidate=None;self.since=None;self.samples=0
            self.confirmed_at=None
        self.last=now
        if not face:
            self.ready=False;self.candidate=None;self.since=None;self.samples=0
            self.confirmed_at=None
            self.message='No face - gaze unavailable'
            return self.active,self.ready
        if self.mode!='auto':
            self.ready=True;self.message='Manual glasses route' if self.mode=='glasses' else 'Manual no-glasses route'
            return self.active,True
        # Do not reclassify eyewear from a profile or heavily turned face.
        if not frontal:
            self.ready=self.active is not None and self.confirmed_at is not None and not self.conflict
            self.message='Keeping last confirmed route during head turn'
            return self.active,self.ready
        if glasses is None or not math.isfinite(glasses):
            candidate=None
        else:
            # Direct probability from a pretrained binary glasses model.
            if glasses>=.80:candidate='mediapipe'
            elif glasses<=.20:candidate='authors'
            else:candidate=None
        if candidate is None:
            self.candidate=None;self.since=None;self.samples=0
            self.ready=bool(self.active is not None and self.confirmed_at is not None and
                            not self.conflict and now-self.confirmed_at<=self.grace)
            self.message=('Brief confidence dip - retaining confirmed route' if self.ready
                          else 'Glasses detection uncertain - calibration paused')
            return self.active,self.ready
        if candidate==self.active and self.confirmed_at is not None:
            self.confirmed_at=now;self.conflict=False;self.ready=True
            self.candidate=candidate;self.since=now;self.samples=self.min_samples
            self.message='Glasses confirmed' if candidate=='mediapipe' else 'No glasses confirmed'
            return self.active,True
        if self.active is not None and candidate!=self.active:self.conflict=True
        if candidate!=self.candidate:
            self.candidate=candidate;self.since=now;self.samples=1
        else:self.samples+=1
        confirmed=self.samples>=self.min_samples and now-self.since>=self.hold
        if confirmed:
            if self.active!=candidate:self.active=candidate;self.generation+=1
            self.confirmed_at=now;self.conflict=False
            self.ready=True
            self.message='Glasses confirmed' if candidate=='mediapipe' else 'No glasses confirmed'
        else:
            self.ready=False
            self.message='Checking stable glasses state'
        return self.active,self.ready
