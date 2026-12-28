export declare const MAX_AUDIO_UPLOAD_BYTES: number;
export declare const MIN_AUDIO_UPLOAD_BYTES: number;
export declare const MAX_RECORDING_DURATION_MS: number;
export declare const MIN_RECORDING_DURATION_MS: number;
export declare const RECORDING_MIME_CANDIDATES: string[];
export declare function parseBaseMime(mimeType: string): string;
export declare function isServerSupportedAudioMime(mimeType: string): boolean;
export declare function selectRecordingMimeType(
  isTypeSupported: ((mimeType: string) => boolean) | undefined,
): string;
export declare function getRecordingSupport(env?: {
  isSecureContext?: boolean;
  mediaDevices?: Pick<MediaDevices, "getUserMedia"> | null;
  MediaRecorder?: typeof MediaRecorder | null;
}): { supported: boolean; code: string; message: string };
export declare function createAudioUploadForm(
  sessionId: string,
  language: "en" | "hi",
  blob: Blob,
  recordingType: string,
  options?: { voiceMode?: boolean },
): FormData;
export declare function prepareRecordingForUpload(
  blob: Blob,
  options?: {
    maxBytes?: number;
    minBytes?: number;
    convertToWav?: (blob: Blob) => Promise<Blob>;
  },
): Promise<{ blob: Blob; mimeType: string; converted: boolean }>;
export declare function encodePcm16Wav(samples: Float32Array, sampleRate?: number): Blob;
export declare function recordingToWavBlob(blob: Blob): Promise<Blob>;
export declare function decodeAudioBase64(audioBase64: string): Uint8Array;
export declare function audioDataUrl(data: unknown): string;
