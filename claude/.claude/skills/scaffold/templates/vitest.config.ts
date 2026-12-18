import { defineConfig } from "vitest/config";

// Postgres tests share one database, so test files run one after another.
export default defineConfig({ test: { include: ["src/**/*.test.ts"], fileParallelism: false } });
