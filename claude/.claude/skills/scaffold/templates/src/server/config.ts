export type Config = {
  databaseUrl: string;
  baseUrl: string;
};

const REQUIRED = ["DATABASE_URL", "BASE_URL"] as const;

/** Reads required environment variables; throws one clear error listing every problem. */
export function loadConfig(env: Record<string, string | undefined> = process.env): Config {
  const missing: string[] = REQUIRED.filter((name) => !env[name]?.trim());
  if (missing.length > 0) {
    throw new Error(
      `Missing required environment variable(s): ${missing.join(", ")}. Copy .env.example to .env.`,
    );
  }
  return {
    databaseUrl: (env.DATABASE_URL as string).trim(),
    baseUrl: (env.BASE_URL as string).trim().replace(/\/+$/, ""),
  };
}

/** For tools that only touch the database (migrations) and must not need the other settings. */
export function loadDatabaseUrl(env: Record<string, string | undefined> = process.env): string {
  const url = env.DATABASE_URL?.trim();
  if (!url) {
    throw new Error(
      "Missing required environment variable(s): DATABASE_URL. Copy .env.example to .env.",
    );
  }
  return url;
}
