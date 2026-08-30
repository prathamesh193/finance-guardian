// Thin fetch layer over the Finance Guardian API. Every call goes through /api,
// which Vite proxies to the FastAPI server in dev and the server itself serves
// in production. Errors are thrown so callers can render a real error state.

async function getJSON(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      detail = res.statusText;
    }
    throw new Error(`${res.status} ${detail}`);
  }
  return res.json();
}

export const api = {
  health: () => getJSON("/api/health"),
  summary: () => getJSON("/api/summary"),
  exceptions: () => getJSON("/api/exceptions"),
  investigations: () => getJSON("/api/investigations"),
  investigation: (id) => getJSON(`/api/investigation/${encodeURIComponent(id)}`),
  audit: () => getJSON("/api/audit"),
  investigateLive: (id, maxSteps = 2) =>
    getJSON(
      `/api/investigate/${encodeURIComponent(id)}?live=true&max_steps=${maxSteps}`,
      { method: "POST" }
    ),
  chat: (id, question, history = [], live = false) =>
    getJSON(`/api/chat/${encodeURIComponent(id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history, live }),
    }),
};
