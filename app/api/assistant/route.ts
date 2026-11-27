import { getSystemPrompt } from "@/lib/prompts";
import { NextResponse } from "next/server";

// A private, single-user Codespaces demo, never a public deployment endpoint.
export async function POST(req: Request) {
  const reply = (data: unknown, status = 200) => NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });
  if (process.env.NODE_ENV !== "development" || process.env.LINGUISNAP_AGENT_ENABLED !== "1") {
    return reply({ error: "Assistant is disabled outside private development." }, 404);
  }
  // Reject cross-origin browser requests. Keep Codespaces port visibility Private.
  const origin = req.headers.get("origin");
  const host = req.headers.get("x-forwarded-host") || req.headers.get("host");
  const previewHost = process.env.CODESPACE_NAME && process.env.GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN
    ? `${process.env.CODESPACE_NAME}-3000.${process.env.GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}` : undefined;
  try {
    if (origin && new URL(origin).host !== host && new URL(origin).host !== req.headers.get("host") && new URL(origin).host !== previewHost) {
      return reply({ error: "Cross-origin request rejected." }, 403);
    }
  } catch { return reply({ error: "Invalid origin." }, 403); }
  if (!req.headers.get("content-type")?.includes("application/json")) return reply({ error: "JSON required." }, 415);
  try {
    const b = await req.json();
    if (!b || typeof b !== "object" || Array.isArray(b)) return reply({ error: "Invalid request." }, 400);
    const { mode = "assistant", engine = "agent", text = "", goal = "", save = false, lang = "zh-all", starred_only = false } = b;
    const isStar = mode === "star";
    if (!isStar && (!["analyze", "recall", "map", "assistant"].includes(mode) || !["agent", "workflow"].includes(engine) ||
      !["zh-all", "en-all", "zh-parse-en-trans"].includes(lang) || typeof text !== "string" || text.length > 1200 ||
      typeof goal !== "string" || goal.length > 800 || typeof save !== "boolean" || typeof starred_only !== "boolean")) return reply({ error: "Invalid input or input too long." }, 400);
    if (mode === "analyze" && !text.trim() || mode === "assistant" && !goal.trim()) return reply({ error: "Enter source text or a learning goal." }, 400);
    const token = process.env.INTERNAL_API_TOKEN?.trim();
    const base = process.env.FASTAPI_BASE_URL?.trim();
    // Do not accidentally send private memory requests to the existing AWS endpoint.
    if (!token || !base || !/^http:\/\/(127\.0\.0\.1|localhost):8000\/?$/.test(base)) return reply({ error: "Assistant service is not configured." }, 503);
    const modelMode = mode === "analyze" || mode === "assistant";
    // Browser inference is BYOK-only; never fall back to the server's evaluation key.
    if (modelMode && b.keyMode !== undefined && b.keyMode !== "byok") return reply({ error: "Personal DeepSeek API key required." }, 400);
    const userKey = modelMode && typeof b.apiKey === "string" ? b.apiKey.trim() : "";
    if (modelMode && (!userKey || userKey.length > 512 || !/^[\x21-\x7E]+$/.test(userKey))) return reply({ error: "Enter a valid DeepSeek API key in the menu." }, 401);
    const upstream = await fetch(`${base.replace(/\/$/, "")}/agent${isStar ? "/star" : ""}`, {
      method: "POST", cache: "no-store", signal: AbortSignal.timeout(110_000),
      headers: { "Content-Type": "application/json", "x-internal-token": token, ...(modelMode ? { "x-assistant-api-key": userKey } : {}) },
      body: JSON.stringify(isStar ? { lesson_id: b.lesson_id, starred: b.starred, source: b.source, analysis: b.analysis } : { mode, engine, text, goal, save, lang, starred_only, systemInstruction: getSystemPrompt(lang) }),
    });
    const result = await upstream.json();
    if (!upstream.ok) return reply({ error: typeof result.detail === "string" ? result.detail : "Backend request failed." }, upstream.status);
    if (isStar) return reply({ id: result.id, starred: result.starred });
    // Operational traces stay in the internal API and evaluation runner, not in browser responses.
    return reply({ answer: result.answer, analysis: result.analysis, memories: result.memories,
      grammar_map: result.grammar_map, saved_id: result.saved_id, saved_starred: result.saved_starred });
  } catch {
    return reply({ error: "Assistant is unavailable or the request timed out. Please try again." }, 503);
  }
}
