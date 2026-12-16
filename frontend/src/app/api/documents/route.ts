// Upload route for the browser (SPEC-0004, REQ-22). The Next.js server calls the backend.
import { ConfigError, uploadDocument } from "@/lib/data";

export async function POST(request: Request) {
  try {
    let form: FormData;
    try {
      form = await request.formData();
    } catch {
      return Response.json({ ok: false, message: "Bir PDF dosyası seçin." }, { status: 400 });
    }
    const file = form.get("file");
    if (!(file instanceof File) || file.size === 0) {
      return Response.json({ ok: false, message: "Bir PDF dosyası seçin." }, { status: 400 });
    }
    const result = await uploadDocument(file);
    if (!result.ok) {
      return Response.json({ ok: false, message: result.message }, { status: result.reason === "not_found" ? 404 : 502 });
    }
    return Response.json(
      { ok: true, created: result.data.created, document: result.data.document },
      { status: result.data.created ? 201 : 200 },
    );
  } catch (error) {
    if (error instanceof ConfigError) return Response.json({ ok: false, message: error.message }, { status: 500 });
    throw error;
  }
}
