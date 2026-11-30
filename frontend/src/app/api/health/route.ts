// Liveness check for the container healthcheck. It does not call the backend, so a Docker
// healthcheck every few seconds does not trigger backend requests (GET /documents, /runs).
export function GET() {
  return Response.json({ status: "ok" });
}
