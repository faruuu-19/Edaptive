import type { NextRequest } from "next/server";

export const runtime = "nodejs";

// Same-origin door to the local speech helper (speech_service, 127.0.0.1:8768). The session
// cookie is forwarded so the helper can ask the backend whether this child's microphone is
// allowed. Audio passes through in memory only; nothing is logged or stored here.
const MAX_BYTES = 30 * 16000 * 2;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const LOCAL = ["localhost", "127.0.0.1", "[::1]"];
// An unparsable Origin (including the literal "null") is never treated as local.
const originHost = (origin: string) => URL.canParse(origin) ? new URL(origin).host : null;
const unavailable = () => Response.json({ detail: "The speech helper is not running." }, { status: 503 });

export async function POST(request: NextRequest, context: { params: Promise<{ studentId: string }> }) {
  const { studentId } = await context.params;
  if (!UUID.test(studentId)) return Response.json({ detail: "Invalid student id." }, { status: 400 });
  const origin = request.headers.get("origin");
  if (origin && originHost(origin) !== request.headers.get("host")) {
    return Response.json({ detail: "Local use only." }, { status: 403 });
  }
  if (request.headers.get("content-type") !== "application/octet-stream") {
    return Response.json({ detail: "Send raw 16 kHz mono PCM16 audio." }, { status: 415 });
  }
  if (Number(request.headers.get("content-length") ?? 0) > MAX_BYTES) {
    return Response.json({ detail: "Audio longer than 30 seconds." }, { status: 413 });
  }
  const speechUrl = process.env.EDAPTIVE_SPEECH_URL ?? "http://127.0.0.1:8768";
  if (!URL.canParse(speechUrl)) return unavailable();
  const target = new URL(speechUrl);
  if (target.protocol !== "http:" || !LOCAL.includes(target.hostname)) return unavailable();

  const audio = await request.arrayBuffer();
  if (audio.byteLength > MAX_BYTES) return Response.json({ detail: "Audio longer than 30 seconds." }, { status: 413 });
  const cookie = request.headers.get("cookie");
  try {
    const upstream = await fetch(new URL(`/transcribe/${studentId}`, target), {
      method: "POST",
      body: audio,
      headers: { "Content-Type": "application/octet-stream", ...(cookie ? { Cookie: cookie } : {}) },
      signal: request.signal,
      cache: "no-store",
      redirect: "error",
    });
    const headers: Record<string, string> = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    const retry = upstream.headers.get("retry-after");
    if (retry) headers["Retry-After"] = retry;
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return unavailable();
  }
}
