#!/usr/bin/env node
// Log the agent's Chrome in to an admin URL with the test account, without the model ever seeing the password.
//
//   creds run -- node login.mjs <url>            log in if the page shows the login form
//   node login.mjs <url> --check                 only report whether a login form is found (no credentials needed)
//
// Reads TF_AGENT_EMAIL and TF_AGENT_PASSWORD from the environment (inject them with `creds run`).
// Talks to Chrome over the DevTools port (AGENT_CHROME_PORT, default 9222). Needs Node 22+ (built-in WebSocket).
// Prints only status words, never values. Exit: 0 ok, 1 login failed, 3 credentials missing, 4 chrome not reachable.
const [url, ...flags] = process.argv.slice(2);
if (!url) { console.error('usage: login.mjs <url> [--check]'); process.exit(2); }
const check = flags.includes('--check');
const email = process.env.TF_AGENT_EMAIL, pass = process.env.TF_AGENT_PASSWORD;
if (!check && (!email || !pass)) { console.error('CREDENTIALS MISSING: TF_AGENT_EMAIL / TF_AGENT_PASSWORD (run through creds run)'); process.exit(3); }
const port = process.env.AGENT_CHROME_PORT || 9222;
const EMAIL = 'input[type=email],input[name=email],input[name=username],input[autocomplete=username],input[autocomplete=email]';
const PASS = 'input[type=password]';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let tab;
try { tab = await (await fetch(`http://127.0.0.1:${port}/json/new?${url}`, { method: 'PUT' })).json(); }
catch { console.error(`CHROME NOT REACHABLE on port ${port}: run agent-chrome.sh first`); process.exit(4); }
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let n = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
const send = (method, params = {}) => new Promise((res) => { const id = ++n; pending.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
const ev = async (expr) => (await send('Runtime.evaluate', { expression: expr, returnByValue: true })).result?.result?.value;
const until = async (expr, ms) => { for (const t = Date.now(); Date.now() - t < ms; await sleep(250)) if (await ev(expr)) return true; return false; };
const has = (sel) => `!!document.querySelector(${JSON.stringify(sel)})`;
const finish = async (code, msg) => { console.log(msg); try { await fetch(`http://127.0.0.1:${port}/json/close/${tab.id}`); } catch {} process.exit(code); };
async function fill(sel, text) {
  await ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});e.focus();e.select&&e.select();})()`);
  await send('Input.insertText', { text });
}
async function enter() {
  for (const type of ['keyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: type === 'keyDown' ? '\r' : undefined });
}

await send('Page.enable');
const onLogin = `location.pathname.includes('login')`;
// Wait for either the login form or a settled non-login page.
const formShown = await until(`${has(EMAIL)} || ${has(PASS)}`, 12000);
if (!formShown) {
  const where = await ev(`location.pathname`);
  if (await ev(onLogin)) await finish(1, `NO FORM FOUND on ${where}`);
  await finish(0, 'ALREADY LOGGED IN');
}
if (check) await finish(0, `FORM FOUND: email=${await ev(has(EMAIL))} password=${await ev(has(PASS))}`);
if (await ev(has(EMAIL))) { await fill(EMAIL, email); if (!(await ev(has(PASS)))) { await enter(); await until(has(PASS), 10000); } }
if (!(await ev(has(PASS)))) await finish(1, 'LOGIN FAILED: no password field');
await fill(PASS, pass);
await enter();
if (await until(`!${onLogin}`, 20000)) await finish(0, 'LOGGED IN');
const alert = await ev(`(document.querySelector('[role=alert]')||{}).innerText||''`);
await finish(1, `LOGIN FAILED: still on the login page${alert ? ' (page says: ' + String(alert).slice(0, 120) + ')' : ''}`);
