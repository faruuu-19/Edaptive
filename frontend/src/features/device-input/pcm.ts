// Pure helpers for microphone audio. No DOM access here, so they can be tested with plain node.

/** Speech-to-text works on 16 kHz mono audio. */
export const PCM_SAMPLE_RATE = 16000;

/**
 * Returns a function that turns chunks at `inRate` into chunks at `outRate`. Each output sample
 * is the average of the input samples it covers, which also softens sounds too high to keep.
 * It remembers its place between chunks, so chunk boundaries do not matter.
 */
export function createDownsampler(inRate: number, outRate = PCM_SAMPLE_RATE): (input: Float32Array) => Float32Array {
  if (!(inRate >= outRate) || outRate <= 0) throw new RangeError('The microphone rate must be at least the output rate.');
  const ratio = inRate / outRate;
  let consumed = 0;
  let next = ratio;
  let sum = 0;
  let count = 0;
  return input => {
    const out = new Float32Array(Math.ceil(input.length / ratio) + 1);
    let n = 0;
    for (let i = 0; i < input.length; i++) {
      sum += input[i];
      count++;
      consumed++;
      if (consumed >= next) {
        out[n++] = sum / count;
        sum = 0;
        count = 0;
        next += ratio;
      }
    }
    return out.slice(0, n);
  };
}

/** Float samples in [-1, 1] to little-endian 16-bit PCM bytes. Louder samples are clipped. */
export function floatToPcm16(samples: Float32Array): Uint8Array {
  const bytes = new Uint8Array(samples.length * 2);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(i * 2, Math.round(s < 0 ? s * 32768 : s * 32767), true);
  }
  return bytes;
}

/** Root mean square loudness of a chunk, 0 for an empty one. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}
