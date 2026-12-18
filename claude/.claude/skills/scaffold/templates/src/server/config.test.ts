import { describe, expect, it } from "vitest";
import { loadConfig } from "./config";

describe("loadConfig", () => {
  it("names every missing variable", () => {
    expect(() => loadConfig({})).toThrow(/DATABASE_URL, BASE_URL/);
  });

  it("strips trailing slashes from BASE_URL", () => {
    const config = loadConfig({ DATABASE_URL: "postgres://x", BASE_URL: "http://localhost:4321/" });
    expect(config.baseUrl).toBe("http://localhost:4321");
  });
});
