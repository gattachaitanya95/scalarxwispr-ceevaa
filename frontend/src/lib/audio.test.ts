import { describe, expect, it } from "vitest";
import { floatToPcm16, pcm16ToFloat, resample } from "./audio";

describe("audio helpers", () => {
  it("converts float to PCM16 with clipping and back", () => {
    const pcm = floatToPcm16(new Float32Array([0, 1, -1, 2, -2, 0.5]));
    expect(Array.from(pcm)).toEqual([0, 32767, -32768, 32767, -32768, 16383]);
    const back = pcm16ToFloat(pcm);
    expect(back[1]).toBeCloseTo(1);
    expect(back[2]).toBeCloseTo(-1);
    expect(back[5]).toBeCloseTo(0.5, 3);
  });

  it("downsamples 48 kHz to 16 kHz (3:1) keeping the waveform", () => {
    const input = new Float32Array(480).map((_, i) => Math.sin((2 * Math.PI * 440 * i) / 48000));
    const out = resample(input, 48000, 16000);
    expect(out.length).toBe(160); // 10 ms either way
    for (let i = 0; i < out.length; i++) {
      expect(out[i]).toBeCloseTo(Math.sin((2 * Math.PI * 440 * i) / 16000), 1);
    }
  });

  it("handles non-integer ratios (44.1 kHz)", () => {
    const out = resample(new Float32Array(441).fill(0.25), 44100, 16000);
    expect(out.length).toBe(160);
    expect(out.every((v) => Math.abs(v - 0.25) < 1e-6)).toBe(true);
  });
});
