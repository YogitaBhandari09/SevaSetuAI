import assert from "node:assert/strict";
import test from "node:test";

import {
  microphoneErrorMessage,
  playbackErrorDetails,
  responseError,
} from "../src/audioErrors.js";

test("response error preserves backend transcription details", async () => {
  const response = new Response(
    JSON.stringify({ detail: "Speech transcription quota is exhausted." }),
    { status: 429, headers: { "Content-Type": "application/json" } },
  );

  assert.equal(
    await responseError(response, "Voice request failed."),
    "Speech transcription quota is exhausted.",
  );
});

test("response error maps timeout when the server has no detail", async () => {
  const response = new Response("not-json", { status: 504 });

  assert.equal(
    await responseError(response, "Voice request failed."),
    "Speech processing timed out. Please try a shorter recording or continue by text.",
  );
});

test("structured backend audio errors use the stage message", async () => {
  const response = new Response(
    JSON.stringify({
      detail: {
        message: "Speech transcription timed out while contacting Gemini.",
        stage: "transcription",
        code: "transcription_timeout",
      },
    }),
    { status: 504, headers: { "Content-Type": "application/json" } },
  );

  assert.equal(
    await responseError(response, "Voice request failed."),
    "Speech transcription timed out while contacting Gemini.",
  );
});

test("response error maps size and unsupported-format statuses", async () => {
  assert.match(
    await responseError(new Response("", { status: 413 }), "Voice request failed."),
    /too large/i,
  );
  assert.match(
    await responseError(new Response("", { status: 415 }), "Voice request failed."),
    /not supported/i,
  );
  assert.match(
    await responseError(new Response("", { status: 422 }), "Voice request failed."),
    /No speech was recognized/i,
  );
});

test("microphone errors identify denied permission and missing devices", () => {
  assert.match(
    microphoneErrorMessage(new DOMException("denied", "NotAllowedError")),
    /permission was denied/i,
  );
  assert.match(
    microphoneErrorMessage(new DOMException("missing", "NotFoundError")),
    /no microphone was found/i,
  );
});

test("autoplay restriction offers a user-gesture playback retry", () => {
  assert.deepEqual(
    playbackErrorDetails(new DOMException("blocked", "NotAllowedError")),
    {
      needsUserGesture: true,
      message: "Automatic audio playback was blocked. Select Play spoken reply to try again.",
    },
  );
});

test("unsupported audio playback reports a useful error without offering retry", () => {
  assert.deepEqual(
    playbackErrorDetails(new DOMException("unsupported", "NotSupportedError")),
    {
      needsUserGesture: false,
      message: "This browser cannot play the generated audio format.",
    },
  );
});
