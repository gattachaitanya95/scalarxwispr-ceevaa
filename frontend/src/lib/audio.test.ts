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

describe("EchoGate", async () => {
  const { EchoGate, rms } = await import("./audio");
  it("measures loudness", () => {
    expect(rms(new Int16Array([0, 0, 0]))).toBe(0);
    expect(rms(new Int16Array([16384, -16384]))).toBeCloseTo(0.5, 2);
  });
  it("passes everything when Ceevaa is not speaking", () => {
    const g = new EchoGate();
    expect(g.pass(0.005, false, 0)).toBe(true);
  });
  it("blocks her own voice leaking back but lets a louder owner barge in", () => {
    const g = new EchoGate();
    let t = 0;
    for (let i = 0; i < 50; i++) expect(g.pass(0.03, true, (t += 40))).toBe(false); // steady leak
    expect(g.pass(0.035, true, (t += 40))).toBe(false); // slightly louder leak: still blocked
    expect(g.pass(0.2, true, (t += 40))).toBe(true); // owner talks over her
    expect(g.pass(0.04, true, (t += 40))).toBe(true); // held open briefly mid-word
    expect(g.pass(0.03, true, (t += 600))).toBe(false); // hold expired
  });
});
