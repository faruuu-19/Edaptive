// Camera frames for in-browser processing (attention monitoring, Track A). Frames are only
// drawn into memory on this page: there is no recording, encoding or upload here.

export type CameraFrameSource = {
  /** Muted, inline video playing the stream. Pass it to MediaPipe's detectForVideo(video, ts). */
  video: HTMLVideoElement;
  /**
   * Calls `cb` at most `fps` times a second while frames are arriving. Returns an unsubscribe.
   * No frames arrive while the tab is hidden, and the source closes itself when the camera stops.
   */
  onFrame(cb: (video: HTMLVideoElement, timestampMs: number) => void): () => void;
  /** Stops delivering frames. Does not stop the stream; DeviceInput owns the camera. */
  close(): void;
};

export function createCameraFrameSource(stream: MediaStream, opts: { fps?: number } = {}): CameraFrameSource {
  const gap = 1000 / Math.max(1, Math.min(opts.fps ?? 5, 15));
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.srcObject = stream;
  void video.play().catch(() => { /* autoplay of a muted stream is allowed; ignore races */ });

  const callbacks = new Set<(video: HTMLVideoElement, timestampMs: number) => void>();
  let last = -Infinity;
  let frame = 0;
  let closed = false;

  const tick = (now: number) => {
    if (closed) return;
    frame = requestAnimationFrame(tick); // first, so a throwing consumer cannot stop the loop
    // A stopped camera leaves its last picture in the video; never hand that out as a new frame.
    if (!stream.active) return api.close();
    if (now - last < gap || video.readyState < 2) return;
    last = now;
    callbacks.forEach(cb => {
      try { cb(video, now); } catch (error) { console.error('Camera frame consumer failed', error); }
    });
  };
  frame = requestAnimationFrame(tick);

  const api: CameraFrameSource = {
    video,
    onFrame(cb) {
      callbacks.add(cb);
      return () => { callbacks.delete(cb); };
    },
    close() {
      closed = true;
      cancelAnimationFrame(frame);
      callbacks.clear();
      video.pause();
      video.srcObject = null;
    },
  };
  return api;
}
