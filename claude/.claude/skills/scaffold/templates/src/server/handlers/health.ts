/** HTTP only: turns a request into a Response. */
export function healthHandler(): Response {
  return Response.json({ status: "ok" });
}
