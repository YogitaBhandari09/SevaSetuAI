function backendDetailMessage(detail) {
  if (typeof detail === "string" && detail.trim()) return detail.trim();
  if (detail && typeof detail === "object") {
    const message = detail.message ?? detail.detail;
    if (typeof message === "string" && message.trim()) return message.trim();
  }
  return "";
}

export async function responseError(response, fallback) {
  try {
    const body = await response.json();
    const detailMessage = backendDetailMessage(body?.detail);
    if (detailMessage) return detailMessage;
  } catch {
    // Use the stage-specific fallback when the server does not return JSON.
  }

  if (response.status === 413) return "The recording is too large. Please record a shorter message.";
  if (response.status === 415) return "This audio format is not supported by the browser service.";
  if (response.status === 422) return "No speech was recognized. Please try again closer to the microphone or continue by text.";
  if (response.status === 429) return "Speech quota is temporarily exhausted. Please continue by text.";
  if (response.status === 502) return "Speech transcription failed. Please retry or continue by text.";
  if (response.status === 503) return "Speech service is unavailable or not configured. Please continue by text.";
  if (response.status === 504) return "Speech processing timed out. Please try a shorter recording or continue by text.";
  return fallback;
}

export function microphoneErrorMessage(error) {
  const name = error && typeof error === "object" ? error.name : "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return "Microphone permission was denied. Allow microphone access in the browser site settings or use text input.";
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone was found. Connect a microphone or use text input.";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "The microphone is busy or could not be opened. Close other apps using it and retry, or use text input.";
  }
  if (name === "SecurityError") {
    return "Microphone access is blocked in this context. Open the HTTPS site in a supported browser or use text input.";
  }
  if (name === "OverconstrainedError") {
    return "The available microphone does not match the requested audio settings. Use text input.";
  }
  if (name === "NotSupportedError") {
    return "This browser cannot record microphone audio. Use a current browser over HTTPS or use text input.";
  }
  if (name === "AbortError") {
    return "Microphone access was interrupted. Please try again or use text input.";
  }
  if (error instanceof Error && error.message) return error.message;
  return "Microphone access is unavailable or recording could not start.";
}

export function playbackErrorDetails(error) {
  if (error instanceof DOMException && error.name === "NotAllowedError") {
    return {
      needsUserGesture: true,
      message: "Automatic audio playback was blocked. Select Play spoken reply to try again.",
    };
  }
  if (error instanceof DOMException && error.name === "NotSupportedError") {
    return {
      needsUserGesture: false,
      message: "This browser cannot play the generated audio format.",
    };
  }
  return {
    needsUserGesture: false,
    message: "Audio playback failed. The text response is still available above.",
  };
}
