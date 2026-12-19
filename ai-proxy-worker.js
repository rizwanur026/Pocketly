// Cloudflare Worker: keeps your AI keys on the server, not inside the app.
// Setup (free): dash.cloudflare.com -> Workers -> Create -> paste this file -> Deploy.
// Settings -> Variables and Secrets (type "Secret"): GROQ_KEY, OPENROUTER_KEY, GEMINI_KEY (add the ones you have).
// Then put the worker URL in index.html: var AI_PROXY="https://YOUR-WORKER.workers.dev";
// After that you can remove the keys from the app (GEM_K / GRQ_K / ORK_K) and rotate them.
// Optional: Settings -> Variables -> ALLOW_ORIGINS = "https://your-pwa-domain.com,https://other.site" (comma separated).
// The Android app (https://localhost, capacitor://localhost) is always allowed.
const BASE = ["https://localhost", "capacitor://localhost", "http://localhost"];
function allowed(env) { return BASE.concat(String(env.ALLOW_ORIGINS || "").split(",").map(s => s.trim()).filter(Boolean)); }
function cors(o) { return { "Access-Control-Allow-Origin": o, "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "POST,OPTIONS", "Vary": "Origin" }; }
async function ask(url, key, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + key }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  const t = j.choices && j.choices[0] && j.choices[0].message && j.choices[0].message.content;
  if (!t) throw new Error((j.error && j.error.message) || "HTTP " + r.status);
  return t;
}
export default {
  async fetch(req, env) {
    const ALLOW = allowed(env), o = req.headers.get("Origin") || "", h = cors(ALLOW.includes(o) ? o : ALLOW[0]);
    if (req.method === "OPTIONS") return new Response(null, { headers: h });
    if (req.method !== "POST") return new Response("ok", { headers: h });
    if (!ALLOW.includes(o)) return new Response(JSON.stringify({ error: "origin not allowed" }), { status: 403, headers: h });
    let q; try { q = JSON.parse(await req.text()); } catch (e) { return new Response(JSON.stringify({ error: "bad request" }), { status: 400, headers: h }); }
    const prompt = String(q.prompt || "").slice(0, 24000); if (!prompt) return new Response(JSON.stringify({ error: "empty" }), { status: 400, headers: h });
    const msg = [{ role: "user", content: prompt }]; let last = "no provider configured";
    try {
      if (env.GROQ_KEY) try { const b = { model: "llama-3.3-70b-versatile", messages: msg, temperature: .3 }; if (q.json) b.response_format = { type: "json_object" }; return new Response(JSON.stringify({ text: await ask("https://api.groq.com/openai/v1/chat/completions", env.GROQ_KEY, b) }), { headers: h }); } catch (e) { last = e.message; }
      if (env.OPENROUTER_KEY) try { return new Response(JSON.stringify({ text: await ask("https://openrouter.ai/api/v1/chat/completions", env.OPENROUTER_KEY, { model: "meta-llama/llama-3.3-70b-instruct:free", messages: msg }) }), { headers: h }); } catch (e) { last = e.message; }
      if (env.GEMINI_KEY) try { const r = await fetch("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent", { method: "POST", headers: { "Content-Type": "application/json", "x-goog-api-key": env.GEMINI_KEY }, body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }] }) }); const j = await r.json(); const t = j.candidates && j.candidates[0].content.parts[0].text; if (t) return new Response(JSON.stringify({ text: t }), { headers: h }); last = (j.error && j.error.message) || "gemini failed"; } catch (e) { last = e.message; }
    } catch (e) { last = e.message; }
    return new Response(JSON.stringify({ error: last }), { status: 502, headers: h });
  }
};
