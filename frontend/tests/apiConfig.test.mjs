import assert from "node:assert/strict";
import test from "node:test";

import {
  LOCAL_API_URL,
  PRODUCTION_API_URL,
  resolveApiBase,
} from "../src/apiConfig.js";

test("explicit VITE_API_URL is trimmed and used in every environment", () => {
  assert.equal(resolveApiBase(" https://api.example.test/ ", { production: true }), "https://api.example.test");
  assert.equal(resolveApiBase("http://127.0.0.1:9000/", { production: false }), "http://127.0.0.1:9000");
});

test("production builds never fall back to localhost", () => {
  assert.equal(resolveApiBase("", { production: true }), PRODUCTION_API_URL);
  assert.equal(resolveApiBase(undefined, { production: true }), "https://sevasetu-ai-api.onrender.com");
  assert.notEqual(PRODUCTION_API_URL, LOCAL_API_URL);
});

test("local development falls back to the local backend", () => {
  assert.equal(resolveApiBase(undefined, { production: false }), LOCAL_API_URL);
});
