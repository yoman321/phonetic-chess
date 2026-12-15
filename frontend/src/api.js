const API_BASE = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:5001";

export async function createSession(color, opponent) {
  const res = await fetch(`${API_BASE}/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      color: color ?? "random",
      opponent: opponent ?? "human",
    }),
  });
  if (!res.ok) throw new Error(`createSession failed: ${res.status}`);
  return res.json();
}

export async function getSession(sessionId) {
  const res = await fetch(`${API_BASE}/sessions/${encodeURIComponent(sessionId)}`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`getSession failed: ${res.status}`);
  return res.json();
}

export async function joinSession(sessionId, playerToken) {
  const res = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/join`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ playerToken: playerToken ?? null }),
    },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `joinSession failed: ${res.status}`);
  }
  return res.json();
}

export async function postMove(sessionId, uci, playerToken) {
  const res = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/move`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uci, playerToken }),
    },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `postMove failed: ${res.status}`);
  }
  return res.json();
}

export async function postSay(sessionId, text, playerToken) {
  const res = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/say`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, playerToken }),
    },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `postSay failed: ${res.status}`);
  }
  return res.json();
}

export async function explainMove(sessionId, ply, playerToken) {
  const res = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/moves/${ply}/explain`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ playerToken }),
    },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `explainMove failed: ${res.status}`);
  }
  return res.json();
}

// Asks the server to play the AI's move if it is the AI's turn. Sent after the
// socket has joined the room, so the AI's move broadcast is not missed.
export async function requestAiTurn(sessionId, playerToken) {
  const res = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/ai-turn`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ playerToken }),
    },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || `requestAiTurn failed: ${res.status}`);
  }
  return res.json();
}
