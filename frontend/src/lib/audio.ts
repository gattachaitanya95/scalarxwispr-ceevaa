// Audio helpers for the live voice session.

/** Float [-1, 1] -> PCM16 little-endian samples. */
export function floatToPcm16(input: Float32Array): Int16Array {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

/** PCM16 -> Float [-1, 1] (for playback). */
export function pcm16ToFloat(input: Int16Array): Float32Array {
  const out = new Float32Array(input.length);
  for (let i = 0; i < input.length; i++) out[i] = input[i] / (input[i] < 0 ? 0x8000 : 0x7fff);
  return out;
}

/** Linear-interpolation resampler (same algorithm as public/worklets/pcm-capture.js). */
export function resample(input: Float32Array, fromRate: number, toRate: number): Float32Array {
  if (fromRate === toRate) return input.slice();
  const ratio = fromRate / toRate;
  const length = Math.floor(input.length / ratio);
  const out = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const pos = i * ratio;
    const j = Math.floor(pos);
    const frac = pos - j;
    const a = input[j];
    const b = input[Math.min(j + 1, input.length - 1)];
    out[i] = a + (b - a) * frac;
  }
  return out;
}

/**
 * Gapless streaming playback of 24 kHz PCM16 chunks. Chunks are scheduled back to back;
 * `flush()` stops everything immediately (barge-in) and drops queued audio.
 */
export class PcmPlayer {
  private ctx: AudioContext;
  private nextTime = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private idleTimer: number | undefined;
  onActiveChange?: (active: boolean) => void;
  private active = false;

  constructor(readonly sampleRate = 24000) {
    this.ctx = new AudioContext({ sampleRate });
  }

  async resume(): Promise<void> {
    if (this.ctx.state === "suspended") await this.ctx.resume();
  }

  play(chunk: ArrayBuffer): void {
    if (chunk.byteLength < 2) return;
    const samples = pcm16ToFloat(new Int16Array(chunk, 0, Math.floor(chunk.byteLength / 2)));
    const buffer = this.ctx.createBuffer(1, samples.length, this.sampleRate);
    buffer.copyToChannel(samples, 0);
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.ctx.destination);
    const startAt = Math.max(this.ctx.currentTime + 0.02, this.nextTime);
    source.start(startAt);
    this.nextTime = startAt + buffer.duration;
    this.sources.add(source);
    source.onended = () => this.sources.delete(source);
    this.setActive(true);
    window.clearTimeout(this.idleTimer);
    const msLeft = (this.nextTime - this.ctx.currentTime) * 1000 + 120;
    this.idleTimer = window.setTimeout(() => this.setActive(false), msLeft);
  }

  /** Barge-in: stop now, drop everything queued. */
  flush(): void {
    for (const s of this.sources) {
      try {
        s.stop();
      } catch {
        /* already stopped */
      }
    }
    this.sources.clear();
    this.nextTime = 0;
    window.clearTimeout(this.idleTimer);
    this.setActive(false);
  }

  async close(): Promise<void> {
    this.flush();
    await this.ctx.close().catch(() => undefined);
  }

  private setActive(value: boolean) {
    if (this.active !== value) {
      this.active = value;
      this.onActiveChange?.(value);
    }
  }
}
