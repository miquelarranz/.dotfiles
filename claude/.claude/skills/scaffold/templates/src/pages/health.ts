import type { APIRoute } from "astro";
import { healthHandler } from "../server/handlers/health";

export const GET: APIRoute = () => healthHandler();
