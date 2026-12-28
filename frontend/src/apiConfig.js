export const PRODUCTION_API_URL = "https://sevasetu-ai-api.onrender.com";
export const LOCAL_API_URL = "http://127.0.0.1:8000";

/**
 * Resolve the backend base URL for the current build.
 * Production builds never silently call localhost when VITE_API_URL is unset.
 */
export function resolveApiBase(configuredUrl, { production = false } = {}) {
  const configured = String(configuredUrl || "").trim().replace(/\/+$/, "");
  if (configured) return configured;
  return production ? PRODUCTION_API_URL : LOCAL_API_URL;
}
