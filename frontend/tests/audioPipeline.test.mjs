import assert from "node:assert/strict";
import test from "node:test";

import {
  audioDataUrl,
  createAudioUploadForm,
  decodeAudioBase64,
  encodePcm16Wav,
  getRecordingSupport,
  isServerSupportedAudioMime,
  prepareRecordingForUpload,
  selectRecordingMimeType,
} from "../src/audioPipeline.js";

test("browser recording is normalized to a valid PCM16 WAV upload", async () => {
  const wav = encodePcm16Wav(new Float32Array([0, 0.5, -0.5]), 16000);
  const bytes = new Uint8Array(await wav.arrayBuffer());

  assert.equal(wav.type, "audio/wav");
  assert.equal(wav.size, 44 + 3 * 2);
  assert.equal(String.fromCharCode(...bytes.slice(0, 4)), "RIFF");
  assert.equal(String.fromCharCode(...bytes.slice(8, 12)), "WAVE");

  const form = createAudioUploadForm("session-123", "en", wav, wav.type);
  const uploadedAudio = form.get("audio");
  assert.equal(uploadedAudio.name, "guest-recording.wav");
  assert.equal(uploadedAudio.type, "audio/wav");
});

test("audio upload form includes the conversation, language, and recorded blob", () => {
  const blob = new Blob(["recorded audio"], { type: "audio/webm;codecs=opus" });
  const form = createAudioUploadForm("session-123", "hi", blob, blob.type);
  const uploadedAudio = form.get("audio");

  assert.equal(form.get("session_id"), "session-123");
  assert.equal(form.get("language"), "hi");
  assert.equal(form.get("voice_mode"), "true");
  assert.equal(uploadedAudio.name, "guest-recording.webm");
  assert.equal(uploadedAudio.type, blob.type);
  assert.equal(uploadedAudio.size, blob.size);
});

test("classic voice upload explicitly enables voice responses and supports opting out", () => {
  const blob = new Blob(["recorded audio"], { type: "audio/wav" });
  const classic = createAudioUploadForm("session-123", "en", blob, "audio/wav", {
    voiceMode: true,
  });
  assert.equal(classic.get("voice_mode"), "true");

  const textOnly = createAudioUploadForm("session-123", "en", blob, "audio/wav", {
    voiceMode: false,
  });
  assert.equal(textOnly.get("voice_mode"), "false");
});

test("empty recording is rejected before upload", () => {
  assert.throws(
    () => createAudioUploadForm("session-123", "en", new Blob([]), "audio/webm"),
    /No audio was captured/,
  );
});

test("TTS response produces an audio data URL and rejects empty payloads", () => {
  assert.equal(
    audioDataUrl({ audio_base64: "YXVkaW8=", mime_type: "audio/wav" }),
    "data:audio/wav;base64,YXVkaW8=",
  );
  assert.throws(() => audioDataUrl({ audio_base64: "" }), /empty audio response/i);
});

test("audio event base64 decodes to the original bytes with the provider MIME type", () => {
  const bytes = decodeAudioBase64("UklGRmRlbW8=" ); // "RIFFdemo"
  assert.equal(Buffer.from(bytes).toString("utf8"), "RIFFdemo");
  assert.equal(
    audioDataUrl({ audio_base64: "UklGRmRlbW8=", mime_type: "audio/wav" }),
    "data:audio/wav;base64,UklGRmRlbW8=",
  );
  assert.equal(
    audioDataUrl({ audio_base64: "UklG\nRmRlbW8=", mime_type: "audio/wav" }),
    "data:audio/wav;base64,UklGRmRlbW8=",
  );
  assert.throws(() => decodeAudioBase64("not-base64!!"), /invalid audio data/i);
  assert.throws(
    () => audioDataUrl({ audio_base64: "UklGRmRlbW8=", mime_type: "text/plain" }),
    /unsupported audio format/i,
  );
});

test("webm recordings upload directly without WAV conversion", async () => {
  let converted = false;
  const blob = new Blob(["webm-bytes".repeat(20)], { type: "audio/webm;codecs=opus" });
  const prepared = await prepareRecordingForUpload(blob, {
    convertToWav: async () => {
      converted = true;
      return new Blob(["wav"], { type: "audio/wav" });
    },
  });

  assert.equal(converted, false);
  assert.equal(prepared.converted, false);
  assert.equal(prepared.mimeType, "audio/webm");
  assert.equal(prepared.blob.type, "audio/webm");

  const form = createAudioUploadForm("session-1", "hi", prepared.blob, prepared.mimeType);
  const uploaded = form.get("audio");
  assert.equal(uploaded.name, "guest-recording.webm");
  assert.equal(uploaded.type, "audio/webm");
});

test("Safari mp4/m4a recordings upload directly without conversion", async () => {
  for (const mime of ["audio/mp4", "audio/mp4;codecs=mp4a.40.2", "audio/x-m4a", "audio/m4a"]) {
    assert.equal(isServerSupportedAudioMime(mime), true);
    const blob = new Blob(["mp4-bytes".repeat(20)], { type: mime });
    const prepared = await prepareRecordingForUpload(blob, {
      convertToWav: async () => {
        throw new Error("should not convert");
      },
    });
    assert.equal(prepared.converted, false);
    assert.equal(prepared.mimeType, mime.split(";")[0]);
    assert.equal(prepared.blob.type, mime.split(";")[0]);
  }
});

test("unsupported browser formats fall back to WAV conversion", async () => {
  const blob = new Blob(["unknown-format".repeat(20)], { type: "audio/x-unknown" });
  const prepared = await prepareRecordingForUpload(blob, {
    convertToWav: async () => encodePcm16Wav(new Float32Array([0, 0.25]), 16000),
  });
  assert.equal(prepared.converted, true);
  assert.equal(prepared.mimeType, "audio/wav");
  assert.equal(prepared.blob.type, "audio/wav");
});

test("empty, too-short, and oversized recordings are rejected before upload", async () => {
  await assert.rejects(
    () => prepareRecordingForUpload(new Blob([])),
    /No audio was captured/,
  );
  await assert.rejects(
    () => prepareRecordingForUpload(new Blob(["tiny"], { type: "audio/webm" }), { minBytes: 100 }),
    /too short/i,
  );
  await assert.rejects(
    () => prepareRecordingForUpload(new Blob(["x".repeat(200)], { type: "audio/webm" }), { maxBytes: 100 }),
    /too large/i,
  );
});

test("browser MIME selection picks the first supported recording format", () => {
  const candidates = [];
  const selected = selectRecordingMimeType((mime) => {
    candidates.push(mime);
    return mime === "audio/mp4";
  });
  assert.equal(selected, "audio/mp4");
  assert.equal(candidates[0], "audio/webm;codecs=opus");
  assert.equal(selectRecordingMimeType(() => false), "");
  assert.equal(selectRecordingMimeType(undefined), "");
});

test("recording support reports insecure context, missing APIs, and success", () => {
  assert.equal(getRecordingSupport({ isSecureContext: false, mediaDevices: {}, MediaRecorder: function () {} }).code, "insecure_context");
  assert.equal(getRecordingSupport({ isSecureContext: true, mediaDevices: null, MediaRecorder: function () {} }).code, "no_get_user_media");
  assert.equal(getRecordingSupport({ isSecureContext: true, mediaDevices: { getUserMedia: () => {} }, MediaRecorder: null }).code, "no_media_recorder");
  assert.equal(getRecordingSupport({ isSecureContext: true, mediaDevices: { getUserMedia: () => {} }, MediaRecorder: function () {} }).supported, true);
});
