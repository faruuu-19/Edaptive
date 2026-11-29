// A 16 kHz mono tap on the microphone stream, for speech-to-text. Audio is only handed to a
// callback on this page, in memory: nothing here records, stores or sends it.

import { createDownsampler, PCM_SAMPLE_RATE } from './pcm';

export type PcmTap = {
  /** Always 16000. */
  sampleRate: number;
  /** Stops the chunks. Does not stop the microphone; DeviceInput owns it. */
  close(): void;
};

// Runs on the audio thread: copies the first channel and posts it in blocks of 2048 samples.
// It is built from this string so no extra file or network request is needed.
const WORKLET = `
class EdaptivePcmTap extends AudioWorkletProcessor {
  constructor() { super(); this.block = new Float32Array(2048); this.n = 0; }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel) {
      for (let i = 0; i < channel.length; i++) {
        this.block[this.n++] = channel[i];
        if (this.n === this.block.length) {
          this.port.postMessage(this.block, [this.block.buffer]);
          this.block = new Float32Array(2048);
          this.n = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor('edaptive-pcm-tap', EdaptivePcmTap);
`;

/**
 * Starts delivering 16 kHz mono Float32 chunks (about 40 ms each) from `stream` to `onChunk`.
 * Call it from a click, so the browser lets the audio start.
 */
export async function createPcmTap(stream: MediaStream, onChunk: (samples: Float32Array) => void): Promise<PcmTap> {
  const context = new AudioContext();
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    void context.close().catch(() => { /* already closed */ });
  };
  try {
    const url = URL.createObjectURL(new Blob([WORKLET], { type: 'text/javascript' }));
    try {
      await context.audioWorklet.addModule(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    const downsample = createDownsampler(context.sampleRate, PCM_SAMPLE_RATE);
    const source = context.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(context, 'edaptive-pcm-tap');
    node.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (!closed) onChunk(downsample(event.data));
    };
    source.connect(node);
    node.connect(context.destination); // the node outputs silence; this only keeps it running
    await context.resume();
  } catch (error) {
    close();
    throw error;
  }
  return { sampleRate: PCM_SAMPLE_RATE, close };
}
