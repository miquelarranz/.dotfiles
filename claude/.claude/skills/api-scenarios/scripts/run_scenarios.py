#!/usr/bin/env python3
"""Run HTTP scenarios against a service and write a proof report (markdown): a summary table, then each
scenario's request and response. Secrets are redacted. Exit 0 if every scenario passed, 1 otherwise.

Usage: run_scenarios.py scenarios.json --out evidence.md [--title T] [--env NS] [--service S] [--mode dev|deploy] [--commit SHA]

scenarios.json:
{
  "base_url": "https://svc.env.internal.example",
  "headers": {"Authorization": "Bearer {{env.JWT}}"},          # sent with every scenario
  "scenarios": [
    {"name": "append consent, happy path", "method": "POST", "path": "/accounts/{{env.ACCOUNT}}/consents",
     "headers": {}, "body": {"channel": "email"},
     "expect": {"status": 201, "json": {"status": "subscribed", "id": "*"}, "contains": "subscribed"},
     "save": {"cid": "id"}},                                      # later scenarios can use {{vars.cid}}
    {"name": "no token is rejected", "method": "GET", "path": "/accounts/x/consents", "no_auth": true,
     "expect": {"status": [401, 403]}}
  ]
}
Optional "auth_exchange": {"url": "https://authapi.../internal/jwt", "from_env": "API_KEY", "to_env": "JWT",
"json_path": "jwt"} swaps a long-lived API key for a short-lived JWT before the scenarios run, inside this process,
so the token is never printed. {{env.NAME}} reads an environment variable (tokens never go in the file); {{vars.x}} is a value saved earlier.
expect.json maps dot paths (a.b.0.c) to a value, or "*" for "exists". expect.status is a number or a list.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

SECRET_HEADERS = {"authorization", "x-api-key", "cookie", "set-cookie", "x-auth-token", "proxy-authorization"}
MAX_BODY = 2000


def subst(value, vars_):
    """Replace {{env.X}} and {{vars.x}} in strings, recursively."""
    if isinstance(value, str):
        def r(m):
            kind, name = m.group(1), m.group(2)
            src = os.environ if kind == "env" else vars_
            if name not in src:
                raise KeyError(f"{kind}.{name} is not set")
            return str(src[name])
        return re.sub(r"\{\{(env|vars)\.([A-Za-z0-9_]+)\}\}", r, value)
    if isinstance(value, dict):
        return {k: subst(v, vars_) for k, v in value.items()}
    if isinstance(value, list):
        return [subst(v, vars_) for v in value]
    return value


def secret_values():
    out = set()
    for k, v in os.environ.items():
        if v and len(v) >= 8 and re.search(r"TOKEN|KEY|JWT|SECRET|PASSWORD|COOKIE", k, re.I):
            out.add(v)
    return out


def redact(text, secrets):
    for s in secrets:
        text = text.replace(s, "[REDACTED]")
    return re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]{16,}", r"\1[REDACTED]", text)


def dig(obj, path):
    for part in path.split("."):
        if isinstance(obj, list):
            obj = obj[int(part)]
        elif isinstance(obj, dict):
            obj = obj[part]
        else:
            raise KeyError(path)
    return obj


def call(base, sc, common, vars_, timeout):
    method = sc.get("method", "GET").upper()
    url = base.rstrip("/") + subst(sc["path"], vars_)
    headers = {} if sc.get("no_auth") else dict(subst(common, vars_))
    headers.update(subst(sc.get("headers", {}), vars_))
    body = subst(sc.get("body"), vars_)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, text, rh = r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        status, text, rh = e.code, e.read().decode("utf-8", "replace"), dict(e.headers)
    except Exception as e:  # connection refused, DNS, timeout
        return {"url": url, "method": method, "req_headers": headers, "req_body": body, "status": None,
                "text": f"{type(e).__name__}: {e}", "ms": int((time.time() - t0) * 1000), "resp_headers": {}}
    return {"url": url, "method": method, "req_headers": headers, "req_body": body, "status": status,
            "text": text, "ms": int((time.time() - t0) * 1000), "resp_headers": rh}


def check(sc, res, vars_):
    fails, exp = [], sc.get("expect", {})
    if "status" in exp:
        want = exp["status"] if isinstance(exp["status"], list) else [exp["status"]]
        if res["status"] not in want:
            fails.append(f"status {res['status']}, expected {' or '.join(map(str, want))}")
    parsed = None
    try:
        parsed = json.loads(res["text"])
    except Exception:
        # MCP (streamable HTTP) answers with server-sent events: use the last `data: {...}` line.
        for line in reversed(res["text"].splitlines()):
            if line.startswith("data:"):
                try:
                    parsed = json.loads(line[5:].strip())
                except Exception:
                    pass
                break
    for path, want in (exp.get("json") or {}).items():
        try:
            got = dig(parsed, path)
            if want != "*" and got != want:
                fails.append(f"json {path} = {got!r}, expected {want!r}")
        except Exception:
            fails.append(f"json {path} missing")
    if exp.get("contains") and exp["contains"] not in res["text"]:
        fails.append(f"body does not contain {exp['contains']!r}")
    for name, path in (sc.get("save") or {}).items():
        try:
            vars_[name] = dig(parsed, path)
        except Exception:
            fails.append(f"could not save {name} from {path}")
    return fails


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="Validation")
    ap.add_argument("--env", default="")
    ap.add_argument("--service", default="")
    ap.add_argument("--mode", default="")
    ap.add_argument("--commit", default="")
    ap.add_argument("--timeout", type=int, default=30)
    a = ap.parse_args()
    spec = json.load(open(a.scenarios))
    base, common = spec["base_url"], spec.get("headers", {})
    ex = spec.get("auth_exchange")
    if ex:  # API key -> JWT, kept in this process only
        try:
            req = urllib.request.Request(ex["url"], headers={"Authorization": "Bearer " + os.environ[ex["from_env"]]})
            with urllib.request.urlopen(req, timeout=a.timeout) as r:
                os.environ[ex.get("to_env", "JWT")] = str(dig(json.loads(r.read().decode()), ex.get("json_path", "jwt")))
        except Exception as e:
            sys.exit(f"AUTH EXCHANGE FAILED ({type(e).__name__}): the API key may be wrong, expired or for another env")
    secrets, vars_, rows = secret_values(), {}, []
    for i, sc in enumerate(spec["scenarios"], 1):
        try:
            res = call(base, sc, common, vars_, a.timeout)
            fails = check(sc, res, vars_) if res["status"] is not None else [res["text"]]
        except KeyError as e:
            res = {"url": base + sc["path"], "method": sc.get("method", "GET"), "req_headers": {}, "req_body": None,
                   "status": None, "text": "", "ms": 0, "resp_headers": {}}
            fails = [f"scenario not run: {e}"]
        rows.append((i, sc, res, fails))
    passed = sum(1 for r in rows if not r[3])
    text = render(rows, passed, a, secrets, MAX_BODY)
    if len(text) > 60000:  # GitHub caps a PR description at 65536 characters
        text = render(rows, passed, a, secrets, 500)
    open(a.out, "w").write(text)
    print(f"{passed}/{len(rows)} scenarios passed -> {a.out}")
    sys.exit(0 if passed == len(rows) else 1)


def render(rows, passed, a, secrets, max_body):
    """The section that goes into the PR description: only what was tested on the deployed service."""
    what = " ".join(x for x in (f"`{a.service}`" if a.service else "", f"at commit `{a.commit[:10]}`" if a.commit else "") if x)
    L = ["<!-- validation:start -->", f"## {a.title}", "",
         f"Tested on an ephemeral env{' with ' + what if what else ''}: **{passed}/{len(rows)} scenarios passed.**", "",
         "| # | Scenario | Request | Expected | Got | Result |", "|---|---|---|---|---|---|"]
    for i, sc, res, fails in rows:
        e = sc.get("expect", {}).get("status", "-")
        e = " or ".join(map(str, e)) if isinstance(e, list) else e
        path = re.sub(r"https?://[^/]+", "", res["url"])
        L.append(f"| {i} | {sc['name']} | `{res['method']} {path}` | {e} | {res['status'] if res['status'] is not None else 'error'} | "
                 f"{'PASS' if not fails else 'FAIL'} |")
    L += ["", "<details>", "<summary>Requests and responses</summary>", ""]
    for i, sc, res, fails in rows:
        L += [f"#### {i}. {sc['name']} — {'PASS' if not fails else 'FAIL'}", "",
              f"`{res['method']} {re.sub(r'https?://[^/]+', '', res['url'])}` ({res['ms']} ms)", ""]
        if res["req_body"] is not None:
            L += ["Request body:", "```json", redact(json.dumps(res["req_body"], indent=2), secrets), "```", ""]
        body = res["text"]
        try:
            body = json.dumps(json.loads(body), indent=2)
        except Exception:
            pass
        body = redact(body, secrets)
        if len(body) > max_body:
            body = body[:max_body] + f"\n... ({len(res['text']) - max_body} more characters)"
        L += [f"Response: **{res['status'] if res['status'] is not None else 'no response'}**", "```", body, "```", ""]
        if fails:
            L += ["Failed checks: " + "; ".join(redact(f, secrets) for f in fails), ""]
    L += ["</details>", "<!-- validation:end -->", ""]
    return "\n".join(L)


if __name__ == "__main__":
    main()
