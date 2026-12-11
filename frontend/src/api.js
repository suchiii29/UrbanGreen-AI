const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();

if (import.meta.env.PROD && !configuredApiBaseUrl) {
  throw new Error(
    "Missing VITE_API_BASE_URL. Set it to the deployed HTTPS backend URL before building the frontend."
  );
}

export const API_BASE_URL = (
  configuredApiBaseUrl || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export function apiUrl(path) {
  return `${API_BASE_URL}/${path.replace(/^\/+/, "")}`;
}
