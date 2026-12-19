// The job's state for the research page to poll (#89). The browser never calls the backend
// itself (REQ-38): this route reads it on the server.
import { getResearch } from "@/lib/data";

export async function GET(_: Request, context: RouteContext<"/api/research/[id]">) {
  const id = Number((await context.params).id);
  if (!Number.isInteger(id) || id < 1) return Response.json({ message: "geçersiz araştırma" }, { status: 400 });
  const result = await getResearch(id);
  if (!result.ok) {
    return Response.json({ message: result.message }, { status: result.reason === "not_found" ? 404 : 502 });
  }
  return Response.json(result.data, { headers: { "cache-control": "no-store" } });
}
