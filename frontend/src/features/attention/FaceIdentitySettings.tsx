"use client";

import { useCallback, useEffect, useState } from 'react';
import { SelfView, useDeviceInput } from '@/features/device-input';
import { clearFaceReference, faceReference, isConsistentEnrolment, saveFaceReference, watchFaces } from './face-verification';

function EnrolFace({ studentId, version, onSaved, onClose }: {
  studentId: string; version: string; onSaved(): void; onClose(): void;
}) {
  const camera = useDeviceInput('camera', studentId);
  const { start, stream } = camera;
  const [message, setMessage] = useState('Starting the camera…');
  useEffect(() => { start(); }, [start]);
  useEffect(() => {
    if (!stream) return;
    const request = new AbortController();
    const timer = setTimeout(() => {
      request.abort();
      setMessage('We couldn’t finish the check. Close setup and try again with one face in good light.');
    }, 25000);
    const samples: number[][] = [];
    void watchFaces(stream, 900, request.signal, result => {
      if (!('embedding' in result)) {
        samples.length = 0;
        setMessage(result.issue === 'several_faces' ? 'Only your child should be in the picture.' : 'Have your child look straight at the camera from a well-lit spot.');
        return;
      }
      samples.push(result.embedding);
      if (!isConsistentEnrolment(samples)) {
        samples.length = 0;
        setMessage('Keep the same child in view until setup finishes.');
        return;
      }
      if (samples.length < 3) { setMessage('Keep looking at the camera. Almost ready.'); return; }
      clearTimeout(timer);
      try { saveFaceReference(studentId, version, samples); onSaved(); }
      catch { setMessage('This browser couldn’t save the face reference.'); }
      finally { request.abort(); }
    }).catch(() => {
      clearTimeout(timer);
      if (!request.signal.aborted) setMessage('Face verification couldn’t start in this browser.');
    });
    return () => { clearTimeout(timer); request.abort(); };
  }, [onSaved, stream, studentId, version]);

  return <div className="stack">
    <SelfView state={camera} onRetry={camera.retry} />
    <p role="status">{message}</p>
    <button type="button" className="btn" onClick={onClose}>Close setup</button>
  </div>;
}

export function FaceIdentitySettings({ studentId, version, cameraAllowed, saving, onChoose }: {
  studentId: string; version: string | null; cameraAllowed: boolean; saving: boolean;
  onChoose(granted: boolean): void;
}) {
  const [enrolling, setEnrolling] = useState(false);
  const closeSetup = useCallback(() => setEnrolling(false), []);
  useEffect(() => {
    if (!version) clearFaceReference(studentId);
  }, [studentId, version]);
  const ready = !!version && !!faceReference(studentId, version);
  return <div className="stack">
    <h3>Face verification</h3>
    <p className="muted">Optional. Set it up in this browser with your child present. A face reference stays in this browser. Edaptive saves no photo or video and class continues if a check needs your attention.</p>
    {version && <p role="status">{ready ? 'Set up on this browser' : 'Allowed. This browser still needs setup.'}</p>}
    {!cameraAllowed && <p>Allow the camera first.</p>}
    <div className="row">
      {version ? <>
        <button type="button" className="btn" disabled={!cameraAllowed || enrolling || saving} onClick={() => setEnrolling(true)}>
          {ready ? 'Set up again' : 'Set up with your child'}
        </button>
        <button type="button" className="btn" disabled={saving} onClick={() => { setEnrolling(false); onChoose(false); }}>Turn off and remove reference</button>
      </> : <button type="button" className="btn" disabled={!cameraAllowed || saving} onClick={() => onChoose(true)}>Allow face verification</button>}
    </div>
    {enrolling && cameraAllowed && version && <EnrolFace studentId={studentId} version={version}
      onSaved={closeSetup} onClose={closeSetup} />}
  </div>;
}
