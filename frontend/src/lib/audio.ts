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

  isActive(): boolean {
    return this.active;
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

/** Loudness of a PCM16 frame, 0..1 (root mean square). */
export function rms(frame: Int16Array): number {
  if (frame.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < frame.length; i++) {
    const v = frame[i] / 32768;
    sum += v * v;
  }
  return Math.sqrt(sum / frame.length);
}

/**
 * Echo gate for speakers without perfect echo cancellation.
 *
 * While Ceevaa is speaking, her own voice can leak back into the mic and Gemini may hear it as the
 * owner (once transcribed as Spanish). During playback we learn the leak level and only pass mic
 * frames that are clearly louder (the owner talking over her = barge-in); quieter frames are sent
 * as silence so the stream timing stays intact. Outside playback everything passes.
 */
export class EchoGate {
  private echoLevel = 0;
  private holdUntil = 0;

  constructor(
    // Floor used before the leak level is learned (start of every reply). Speaker leak into a laptop
    // mic is typically ~0.01-0.05 RMS; someone talking into the mic is ~0.1-0.3.
    private readonly minLevel = 0.06,
    private readonly ratio = 2.5, // owner must be this much louder than the leak
    private readonly holdMs = 400, // once the owner barges in, keep the mic open briefly
  ) {}

  /** Returns true if this frame should be sent as-is, false to send silence instead. */
  pass(level: number, playing: boolean, now: number): boolean {
    if (!playing) {
      this.echoLevel *= 0.9; // decay once playback stops
      return true;
    }
    if (now < this.holdUntil) return true;
    const threshold = Math.max(this.minLevel, this.echoLevel * this.ratio);
    if (level > threshold) {
      this.holdUntil = now + this.holdMs;
      return true;
    }
    this.echoLevel = this.echoLevel * 0.95 + level * 0.05; // learn the leak level
    return false;
  }
}
