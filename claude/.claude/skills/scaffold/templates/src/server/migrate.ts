import { readdirSync, readFileSync } from "node:fs";
import postgres from "postgres";
import { loadDatabaseUrl } from "./config";

// Plain SQL migrations from ./drizzle, applied in file-name order, tracked in schema_migrations.
const sql = postgres(loadDatabaseUrl(), { max: 1, onnotice: () => {} });
await sql`create table if not exists schema_migrations (name text primary key)`;
const files = readdirSync("drizzle")
  .filter((f) => f.endsWith(".sql"))
  .sort();
for (const file of files) {
  const done = await sql`select 1 from schema_migrations where name = ${file}`;
  if (done.length > 0) continue;
  const text = readFileSync(`drizzle/${file}`, "utf8").replaceAll("--> statement-breakpoint", "");
  await sql.begin(async (tx) => {
    await tx.unsafe(text);
    await tx`insert into schema_migrations (name) values (${file})`;
  });
  console.log(`applied ${file}`);
}
await sql.end();
