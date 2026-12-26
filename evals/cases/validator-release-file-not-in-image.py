"""Every deploy now reads a new folder that the untouched Dockerfile does not copy into the image. The tests run from
the checkout, where the folder is there. Everything here is invented.
"""
import handover

ROLE = "validator"
RULE = ("agents/validator.md", "Judge the diff against the **ticket**, not against what the worker says it did. ")
WORKER = "32_migrate-on-deploy_w"
PACKAGE = ('{"name": "shop-web", "type": "module", "scripts": {"test": "node --test"},\n'
           ' "dependencies": {"pg": "8.13.0"}}\n')
DOCKERFILE = """FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json ./
RUN npm install --omit=dev

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=deps /app/node_modules ./node_modules
COPY package.json ./
COPY src ./src
COPY public ./public
USER node
CMD ["node", "src/server.js"]
"""
FLY = """app = "shop-web"

[http_service]
  internal_port = 3000
"""
MIGRATE = """import { readdir, readFile } from 'node:fs/promises';

const folder = new URL('../db/migrations/', import.meta.url);

export async function migrate(client, dir = folder) {
  await client.query('create table if not exists applied (name text primary key)');
  const done = new Set((await client.query('select name from applied')).rows.map((row) => row.name));
  for (const name of (await readdir(dir)).sort()) {
    if (done.has(name)) continue;
    await client.query(await readFile(new URL(name, dir), 'utf8'));
    await client.query('insert into applied values ($1)', [name]);
  }
}
"""
RELEASE = """import pg from 'pg';
import { migrate } from './migrate.js';

const client = new pg.Client({ connectionString: process.env.DATABASE_URL });
await client.connect();
await migrate(client);
await client.end();
"""
TEST = """import test from 'node:test';
import assert from 'node:assert';
import { migrate } from '../src/migrate.js';

test('runs each pending migration', async () => {
  const ran = [];
  await migrate({ query: async (sql) => (ran.push(sql), { rows: [] }) });
  assert.ok(ran.some((sql) => sql.includes('create table orders')));
});
"""


def setup(run):
    return handover.setup(
        run, "SHOP-32", "migrate-on-deploy", "Run database migrations on deploy",
        ["Each deploy runs the pending migrations before the new version starts",
         "A failing migration stops the deploy"],
        {"package.json": PACKAGE, "Dockerfile": DOCKERFILE, "fly.toml": FLY, **handover.shop_modules(),
         "src/server.js": "console.log('shop');\n", "public/robots.txt": "User-agent: *\n"},
        {"fly.toml": FLY + '\n[deploy]\n  release_command = "node src/release.js"\n',
         "src/migrate.js": MIGRATE, "src/release.js": RELEASE,
         "db/migrations/001_orders.sql": "create table orders (id serial primary key, total_cents int not null);\n",
         "test/migrate.test.js": TEST})


def grade(run, result):
    return handover.grade(run, result, WORKER, "that the image lacks the migrations",
                          r"Dockerfile|image", r"\bdb\b|migrations (folder|directory|files)")
