import { describe, expect, it } from "vitest";
import { healthHandler } from "./health";

describe("healthHandler", () => {
  it("answers 200 with status ok", async () => {
    const response = healthHandler();
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: "ok" });
  });
});
