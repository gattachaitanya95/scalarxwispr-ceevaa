// Mic capture for Gemini Live: downsample the AudioContext rate (usually 48 kHz) to 16 kHz mono
// PCM16 and post ~40 ms frames to the main thread. Mirrors src/lib/audio.ts (unit-tested there).
const TARGET_RATE = 16000;
const FRAME_SAMPLES = 640; // 40 ms at 16 kHz

class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / TARGET_RATE;
    this.pos = 0; // fractional read position carried across blocks
    this.prev = 0; // last input sample of the previous block (for interpolation)
    this.out = new Int16Array(FRAME_SAMPLES);
    this.filled = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    while (this.pos < channel.length) {
      const i = Math.floor(this.pos);
      const frac = this.pos - i;
      const a = i === 0 ? this.prev : channel[i - 1];
      const b = channel[i];
      const s = Math.max(-1, Math.min(1, a + (b - a) * frac));
      this.out[this.filled++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.filled === FRAME_SAMPLES) {
        this.port.postMessage(this.out.buffer, [this.out.buffer]);
        this.out = new Int16Array(FRAME_SAMPLES);
        this.filled = 0;
      }
      this.pos += this.ratio;
    }
    this.pos -= channel.length;
    this.prev = channel[channel.length - 1];
    return true;
  }
}

registerProcessor("pcm-capture", PcmCaptureProcessor);
