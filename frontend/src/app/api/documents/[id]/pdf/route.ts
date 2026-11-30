// The PDF of a document for the iframe of the row panel (SPEC-0004, REQ-10). api: streams the
// backend response. mock: reads <MOCK_PDF_DIR>/<CODE>/<original_filename>.
import { ConfigError, getPdf } from "@/lib/data";

function text(message: string, status: number) {
  return new Response(message, { status, headers: { "content-type": "text/plain; charset=utf-8" } });
}

export async function GET(_request: Request, { params }: RouteContext<"/api/documents/[id]/pdf">) {
  const id = Number((await params).id);
  if (!Number.isInteger(id) || id < 1) return text("Geçersiz doküman numarası.", 404);
  try {
    const result = await getPdf(id);
    if (!result.ok) return text(result.message, result.reason === "not_found" ? 404 : 502);
    return new Response(result.data.body, {
      headers: {
        "content-type": "application/pdf",
        "content-disposition": `inline; filename="${encodeURIComponent(result.data.filename)}"`,
        "cache-control": "private, no-store",
      },
    });
  } catch (error) {
    if (error instanceof ConfigError) return text(error.message, 500);
    throw error;
  }
}
