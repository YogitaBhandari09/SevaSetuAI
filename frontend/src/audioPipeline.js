export const MAX_AUDIO_UPLOAD_BYTES = 8 * 1024 * 1024;
export const MIN_AUDIO_UPLOAD_BYTES = 100;
export const MAX_RECORDING_DURATION_MS = 60_000;
export const MIN_RECORDING_DURATION_MS = 500;

// Ordered from the most widely supported compact speech format to Safari's MP4/AAC.
export const RECORDING_MIME_CANDIDATES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/mp4;codecs=mp4a.40.2",
  "audio/mp4",
  "audio/ogg;codecs=opus",
  "audio/ogg",
];

const SERVER_SUPPORTED_AUDIO_TYPES = new Set([
  "audio/wav",
  "audio/x-wav",
  "audio/wave",
  "audio/webm",
  "audio/ogg",
  "audio/mp4",
  "audio/m4a",
  "audio/x-m4a",
  "audio/mpeg",
  "audio/mp3",
  "audio/aac",
]);

const EXTENSION_BY_MIME = {
  "audio/wav": "wav",
  "audio/x-wav": "wav",
  "audio/wave": "wav",
  "audio/webm": "webm",
  "audio/ogg": "ogg",
  "audio/mp4": "m4a",
  "audio/m4a": "m4a",
  "audio/x-m4a": "m4a",
  "audio/mpeg": "mp3",
  "audio/mp3": "mp3",
  "audio/aac": "aac",
};

export function parseBaseMime(mimeType) {
  return String(mimeType || "").split(";", 1)[0].trim().toLowerCase();
}

export function isServerSupportedAudioMime(mimeType) {
  return SERVER_SUPPORTED_AUDIO_TYPES.has(parseBaseMime(mimeType));
}

export function selectRecordingMimeType(isTypeSupported) {
  if (typeof isTypeSupported !== "function") return "";
  for (const candidate of RECORDING_MIME_CANDIDATES) {
    try {
      if (isTypeSupported(candidate)) return candidate;
    } catch {
      // Try the next candidate if a browser throws for a probed type.
    }
  }
  return "";
}

export function getRecordingSupport(env = {}) {
  const secureContext = env.isSecureContext ?? globalThis.isSecureContext;
  const mediaDevices = env.mediaDevices ?? globalThis.navigator?.mediaDevices;
  const Recorder = env.MediaRecorder ?? globalThis.MediaRecorder;

  if (secureContext === false) {
    return {
      supported: false,
      code: "insecure_context",
      message:
        "Microphone access requires a secure HTTPS connection (or localhost). " +
        "Open the deployed HTTPS site or continue by text.",
    };
  }
  if (!mediaDevices || typeof mediaDevices.getUserMedia !== "function") {
    return {
      supported: false,
      code: "no_get_user_media",
      message:
        "This browser does not expose microphone capture. Use a current Chrome, Edge, " +
        "Firefox or Safari over HTTPS, or continue by text.",
    };
  }
  if (typeof Recorder !== "function") {
    return {
      supported: false,
      code: "no_media_recorder",
      message:
        "This browser does not support MediaRecorder audio capture. " +
        "Please continue with text input.",
    };
  }
  return {
    supported: true,
    code: "ok",
    message: "Microphone recording is available in this browser.",
  };
}

export function createAudioUploadForm(
  sessionId,
  language,
  blob,
  recordingType,
  { voiceMode = true } = {},
) {
  if (!blob || !blob.size) {
    throw new Error("No audio was captured. Please try recording again.");
  }

  const baseType = parseBaseMime(recordingType || blob.type || "audio/webm");
  const extension = EXTENSION_BY_MIME[baseType] || "webm";
  const uploadBlob = blob.type
    ? blob
    : new Blob([blob], { type: baseType });
  const form = new FormData();
  form.append("session_id", sessionId);
  form.append("language", language);
  form.set("voice_mode", voiceMode ? "true" : "false");
  form.append("audio", uploadBlob, `guest-recording.${extension}`);
  return form;
}

/**
 * Upload the browser recording directly when its format is already accepted by
 * the backend/Gemini. Only convert to PCM16 WAV as a fallback for an
 * unrecognised browser MIME type.
 */
export async function prepareRecordingForUpload(
  blob,
  {
    maxBytes = MAX_AUDIO_UPLOAD_BYTES,
    minBytes = MIN_AUDIO_UPLOAD_BYTES,
    convertToWav = recordingToWavBlob,
  } = {},
) {
  if (!blob || !blob.size) {
    throw new Error("No audio was captured. Please try recording again.");
  }
  if (blob.size < minBytes) {
    throw new Error("The recording is too short. Please speak for at least a second and retry.");
  }
  if (blob.size > maxBytes) {
    throw new Error("The recording is too large. Please record a shorter message.");
  }

  const rawMime = parseBaseMime(blob.type || "audio/webm");
  if (isServerSupportedAudioMime(rawMime)) {
    const uploadBlob = new Blob([blob], { type: rawMime });
    return { blob: uploadBlob, mimeType: rawMime, converted: false };
  }

  const wav = await convertToWav(blob);
  if (!wav || !wav.size) {
    throw new Error("No audio was captured. Please try recording again.");
  }
  if (wav.size > maxBytes) {
    throw new Error("The recording is too large. Please record a shorter message.");
  }
  const wavBlob = wav.type === "audio/wav" ? wav : new Blob([wav], { type: "audio/wav" });
  return { blob: wavBlob, mimeType: "audio/wav", converted: true };
}

const TARGET_SAMPLE_RATE = 16000;

function writeAscii(view, offset, text) {
  for (let i = 0; i < text.length; i += 1) {
    view.setUint8(offset + i, text.charCodeAt(i));
  }
}

export function encodePcm16Wav(samples, sampleRate = TARGET_SAMPLE_RATE) {
  const dataBytes = samples.length * 2;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);
  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeAscii(view, 36, "data");
  view.setUint32(40, dataBytes, true);
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

export async function recordingToWavBlob(blob) {
  if (!blob.size) {
    throw new Error("No audio was captured. Please try recording again.");
  }
  const OfflineCtx = globalThis.OfflineAudioContext || globalThis.webkitOfflineAudioContext;
  if (typeof OfflineCtx !== "function") {
    throw new Error("Audio conversion is not supported in this browser.");
  }
  let decoded;
  try {
    const decodeContext = new OfflineCtx(1, 1, TARGET_SAMPLE_RATE);
    decoded = await decodeContext.decodeAudioData(await blob.arrayBuffer());
  } catch {
    throw new Error("The recording could not be processed in this browser. Please try recording again.");
  }
  const frameCount = Math.max(1, Math.ceil(decoded.duration * TARGET_SAMPLE_RATE));
  const renderContext = new OfflineCtx(1, frameCount, TARGET_SAMPLE_RATE);
  const source = renderContext.createBufferSource();
  source.buffer = decoded;
  source.connect(renderContext.destination);
  source.start();
  const rendered = await renderContext.startRendering();
  const samples = rendered.getChannelData(0);
  if (!samples.length) {
    throw new Error("No audio was captured. Please try recording again.");
  }
  return encodePcm16Wav(samples, TARGET_SAMPLE_RATE);
}

export function decodeAudioBase64(audioBase64) {
  if (typeof audioBase64 !== "string" || !audioBase64.trim()) {
    throw new Error("Speech service returned an empty audio response.");
  }
  const normalized = audioBase64.replace(/\s+/g, "");
  if (normalized.length % 4 !== 0 || !/^[A-Za-z0-9+/]*={0,2}$/.test(normalized)) {
    throw new Error("Speech service returned invalid audio data.");
  }
  let binary;
  try {
    binary = globalThis.atob(normalized);
  } catch {
    throw new Error("Speech service returned invalid audio data.");
  }
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  if (!bytes.length) {
    throw new Error("Speech service returned an empty audio response.");
  }
  return bytes;
}

export function audioDataUrl(data) {
  if (!data || typeof data.audio_base64 !== "string" || !data.audio_base64.trim()) {
    throw new Error("Speech service returned an empty audio response.");
  }
  const mimeType = data.mime_type || "audio/wav";
  if (typeof mimeType !== "string" || !mimeType.toLowerCase().startsWith("audio/")) {
    throw new Error("Speech service returned an unsupported audio format.");
  }
  decodeAudioBase64(data.audio_base64);
  const base64 = data.audio_base64.replace(/\s+/g, "");
  return `data:${mimeType};base64,${base64}`;
}
