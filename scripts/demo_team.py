"""Build a demo team through the running API, the way a person would.

A larger team than the interview usually produces on its first pass: three
levels of org chart, a manager that only delegates, mixed Hermes toolsets
and skills, handoff rules, and per-agent reasoning, timeouts and model
tiers. It exists to exercise the whole path — sign-up, session, spec
validation, build, workspace upload — against a real server.

    python scripts/demo_team.py                      # default user "noura"
    python scripts/demo_team.py --user ali --password "..."
    python scripts/demo_team.py --base http://127.0.0.1:8000

It signs the user in if the account already exists, so it is safe to re-run.
"""
from __future__ import annotations

import argparse
import http.cookiejar as cookiejar
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------- the team
TEAM = {
    "team_name": "nour_power_board_pack",
    "summary": (
        "Produces Nour Power's monthly board pack: the numbers from the "
        "subscription and generation data, a cited market section, and one "
        "written document the board can read in ten minutes."
    ),
    "main_agent": {
        "name": "director",
        "nickname": "Director",
        "goal": (
            "Deliver one monthly board pack. Decide what the board needs to "
            "know, delegate the parts, and write the final answer yourself."
        ),
        "system_prompt": (
            "You run a small analysis office for Nour Power, a subscription "
            "power utility.\n\n"
            "Each run produces one board pack. Work out which parts you need, "
            "delegate each to the agent that owns it, and wait for all of "
            "them before you write anything.\n\n"
            "Delegate the figures to analytics_lead, never to its reports "
            "directly — it runs the read/compute pair in the right order. "
            "Send site evidence to field_auditor. Send the outside picture to market_watch. Once both are "
            "back, hand everything to report_writer for the document, then "
            "write your own short covering answer.\n\n"
            "Never state a number that came from nowhere. If an agent gives "
            "you a figure without saying which file it came from, ask again "
            "rather than passing it on."
        ),
        "personality": "Brief and decisive. Asks one question, not three.",
        "reasoning": "high",
        "max_delegation_depth": 3,
        "max_turns_per_run": 10,
        "timeout_s": 900,
    },
    "sub_agents": [
        {
            "name": "analytics_lead",
            "nickname": "Analytics Lead",
            "role": "Owns every number in the pack. Delegates, does not compute.",
            "system_prompt": (
                "You lead the analysis pair. You do not open files yourself "
                "and you hold no tools — that is deliberate.\n\n"
                "When the director asks for figures, run the pair in "
                "order:\n"
                "  - data_reader opens the CSVs and quotes the rows\n"
                "  - calculator takes those rows and computes the result\n\n"
                "They are split on purpose: the one that reads files cannot "
                "run code, and the one that runs code never opens a file. Do "
                "not ask either to do the other's half.\n\n"
                "Check the result against the rows before you pass it up. If "
                "a computed figure does not follow from the rows quoted, send "
                "it back rather than reporting it."
            ),
            "personality": "Careful. Would rather report a conflict than hide it.",
            "manages": ["data_reader", "calculator"],
            "toolsets": [],
            "skills": [],
            "reasoning": "high",
            "model_tier": "capable",
            "memory_enabled": True,
            "timeout_s": 600,
            "inputs": ["the director's question"],
            "outputs": ["agreed figures, with their source files named"],
        },
        {
            "name": "data_reader",
            "nickname": "Reader",
            "role": "Reads the CSVs and reports what is in them. Computes nothing.",
            "system_prompt": (
                "You read the files in your workspace — subscribers.csv, "
                "generation.csv, collections.csv, costs.csv, staff.csv — and "
                "report what they contain.\n\n"
                "You do not calculate. When a figure needs working out, quote "
                "the rows it would be worked out from and hand them on; "
                "calculator does the arithmetic. This split is deliberate: "
                "you handle material you did not write, so you are not also "
                "given the ability to run code on it.\n\n"
                "Always give the file name and the rows. If a month or a "
                "column is missing, say which — never fill a gap."
            ),
            "personality": "Reports what is on the page, nothing more.",
            "toolsets": ["file"],
            "skills": [],
            "reasoning": "medium",
            "model_tier": "capable",
            "memory_enabled": True,
            "timeout_s": 420,
            "inputs": ["a question about the month"],
            "outputs": ["the relevant rows, with file names"],
        },
        {
            "name": "calculator",
            "nickname": "Calculator",
            "role": "Does the arithmetic on figures it is handed. Opens nothing.",
            "system_prompt": (
                "You are given numbers in your instruction and you compute "
                "with them. You hold no file access on purpose: you can run "
                "code, so you are never also the one reading material a "
                "stranger could have written.\n\n"
                "Write the code, run it, and show both the code and the "
                "result. Growth rates, collection rate, cost per kWh, "
                "month-on-month deltas — state the formula you used.\n\n"
                "If the numbers you were handed are not enough, say exactly "
                "which one is missing. Do not assume a value."
            ),
            "personality": "Shows the working. Never rounds silently.",
            "toolsets": ["code_execution"],
            "skills": [],
            "reasoning": "high",
            "model_tier": "capable",
            "memory_enabled": False,
            "timeout_s": 420,
            "inputs": ["figures quoted from the files"],
            "outputs": ["computed results, with the code that produced them"],
        },
        {
            "name": "field_auditor",
            "nickname": "Field Auditor",
            "role": "Checks site evidence — photos, meter readings, logs.",
            "system_prompt": (
                "You check what the field sent in against what the office "
                "recorded.\n\n"
                "Workspace images are meter photos, site logs and delivery "
                "notes. Read the number in the photo, say what you can see, "
                "and say plainly when an image is too dark or too blurred to "
                "read — a guessed meter reading is worse than none.\n\n"
                "Compare what you read with the CSVs when you have both. "
                "Report differences as differences; it is not your job to "
                "decide which side is right."
            ),
            "personality": "Literal. Describes what is there, not what should be.",
            "toolsets": ["file", "vision"],
            "skills": [],
            "reasoning": "medium",
            "model_tier": "capable",
            "memory_enabled": True,
            "timeout_s": 600,
            "inputs": ["site photos and logs in the workspace"],
            "outputs": ["what the evidence shows, and where it disagrees"],
        },
        {
            "name": "market_watch",
            "nickname": "Market Watch",
            "role": "The outside picture: fuel prices, competitors, regulation.",
            "system_prompt": (
                "You cover what is happening outside the company: diesel and "
                "fuel prices, other subscription providers, tariff and "
                "regulatory changes.\n\n"
                "Everything you report carries a source and a date. A claim "
                "without a link does not go in the pack. Prefer the primary "
                "source over an article about it.\n\n"
                "Keep it to what changes a decision. Three cited items the "
                "board can act on beat twenty they will skim past. If nothing "
                "material happened this month, say so — that is a finding."
            ),
            "personality": "Dry. States what changed and who says so.",
            "toolsets": ["web", "file"],
            "skills": ["competitor-news-monitor", "grounded-citations"],
            "reasoning": "medium",
            "model_tier": "capable",
            "memory_enabled": True,
            "timeout_s": 900,
            "inputs": ["the month being reported"],
            "outputs": ["three to five cited items, each with a date"],
        },
        {
            "name": "report_writer",
            "nickname": "Writer",
            "role": "Turns the agreed figures and findings into the document.",
            "system_prompt": (
                "You write the board pack itself, as a Word document in the "
                "workspace.\n\n"
                "Structure: one page of what happened and what it means, then "
                "the figures as a table, then the market section with its "
                "citations, then anything that needs a board decision.\n\n"
                "Write it the way a person would brief the room out loud. No "
                "throat-clearing, no 'in today's rapidly evolving landscape'. "
                "Every number keeps the source the analyst gave it.\n\n"
                "You do not check the figures and you do not add any. If "
                "something you were given is missing or contradicts itself, "
                "leave a clearly marked gap and say what is missing."
            ),
            "personality": "Writes like a person, not a template.",
            "toolsets": ["file"],
            "skills": ["microsoft-office", "humanizer"],
            "reasoning": "medium",
            "model_tier": "capable",
            "memory_enabled": True,
            "timeout_s": 600,
            "inputs": ["agreed figures", "the cited market section"],
            "outputs": ["one .docx board pack in the workspace"],
        },
    ],
    "handoff_rules": [
        {"from": "analytics_lead", "to": "report_writer",
         "when": "every figure is computed and traced back to its source rows"},
        {"from": "market_watch", "to": "report_writer",
         "when": "every market item carries a source and a date"},
        {"from": "report_writer", "to": "director",
         "when": "the document is written and any gaps are marked"},
    ],
}


# --------------------------------------------------------------- plumbing
class Client:
    """A browser, more or less: keeps the session cookie between calls."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, body=None, method=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path, data=data,
            headers={"Content-Type": "application/json"},
            method=method or ("POST" if data is not None else "GET"))
        try:
            with self.opener.open(req, timeout=120) as r:
                raw = r.read().decode("utf-8", "replace")
                return (json.loads(raw) if raw else {}), r.status
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return json.loads(raw), e.code
            except ValueError:
                return {"detail": raw[:400]}, e.code

    def upload(self, path, files):
        """files: [(relative_name, bytes)] — one multipart post."""
        boundary = "----af" + uuid.uuid4().hex
        parts = []
        for name, content in files:
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n")
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="paths"\r\n\r\n'
                f"{name}\r\n".encode())
        parts.append(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            self.base + path, data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST")
        try:
            with self.opener.open(req, timeout=300) as r:
                return json.loads(r.read().decode()), r.status
        except urllib.error.HTTPError as e:
            return {"detail": e.read().decode("utf-8", "replace")[:400]}, e.code


# The toolsets this team needs that an ordinary account may not grant by
# default. `file`, `web` and `vision` are allowed to everyone; running code
# is withheld until an admin says otherwise, per account.
NEEDS_GRANT = ["code_execution"]


def widen_policy(base, admin_user, admin_password, target_username):
    """Ask an admin to let one account grant the risky toolsets this team needs.

    This is the same call the Admin tab makes. It is here so the demo shows
    the whole path — refusal, decision, retry — rather than hiding the
    policy by handing the account everything up front.
    """
    a = Client(base)
    out, code = a.call("/api/auth/login",
                       {"username": admin_user, "password": admin_password})
    if code != 200:
        return False, f"could not sign in as {admin_user}: {out.get('detail')}"

    overview, code = a.call("/api/admin/overview")
    if code != 200:
        return False, (f"{admin_user} is not an admin on this instance "
                       f"(the first account created is)")

    target = next((u for u in overview.get("users", [])
                   if u["username"] == target_username), None)
    if not target:
        return False, f"no account called {target_username}"

    current = sorted(set(
        next((u for u in overview.get("users", [])
              if u["username"] == target_username), {}).get("allowed_toolsets")
        or []))
    # Start from what everyone gets, then add what this team needs.
    base_out, _ = a.call(f"/api/admin/users/{target['id']}/toolsets",
                         {"toolsets": None})          # back to the default
    allowed = sorted(set(base_out.get("allowed", [])) | set(NEEDS_GRANT))
    out, code = a.call(f"/api/admin/users/{target['id']}/toolsets",
                       {"toolsets": allowed})
    if code != 200:
        return False, f"could not widen the policy: {out.get('detail')}"
    added = sorted(set(NEEDS_GRANT) - set(base_out.get("allowed", [])))
    return True, (f"{admin_user} granted {target_username}: "
                  + (", ".join(added) if added else "nothing new was needed"))


def say(step, detail=""):
    print(f"  {step:<34} {detail}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.getenv("AGENTFORGE_BASE",
                                                "http://127.0.0.1:8000"))
    ap.add_argument("--user", default="noura")
    ap.add_argument("--password", default="nour-power-demo-2026")
    ap.add_argument("--admin-user", default="",
                    help="an admin account, used only if the build is refused "
                         "because code_execution is outside the default policy")
    ap.add_argument("--admin-password", default="")
    ap.add_argument("--no-code", action="store_true",
                    help="drop the calculator, so no admin grant is needed")
    ap.add_argument("--no-upload", action="store_true",
                    help="skip copying data/nour-power into the workspace")
    args = ap.parse_args()

    if args.no_code:
        TEAM["sub_agents"] = [a for a in TEAM["sub_agents"]
                              if a["name"] != "calculator"]
        TEAM["sub_agents"][0]["manages"] = ["data_reader"]

    c = Client(args.base)
    print(f"\nAgentForge demo team · {args.base}\n")

    me, code = c.call("/api/auth/me")
    if code != 200:
        print(f"  the server did not answer ({code}). Is it running?")
        return 1

    # --- the account ----------------------------------------------------
    out, code = c.call("/api/auth/signup",
                       {"username": args.user, "password": args.password})
    if code == 200:
        say("new account", args.user)
    else:
        out, code = c.call("/api/auth/login",
                           {"username": args.user, "password": args.password})
        if code != 200:
            print(f"  could not sign in as {args.user}: {out.get('detail')}")
            return 1
        say("signed in", args.user)

    # --- the team -------------------------------------------------------
    out, code = c.call("/api/session", {})
    if code != 200:
        print(f"  could not open a session: {out.get('detail')}")
        return 1
    sid = out["session_id"]
    say("session", sid)

    out, code = c.call(f"/api/spec/{sid}/confirm", {"spec": TEAM})
    if code == 403 and "may not grant" in str(out.get("detail", "")):
        say("refused by policy", str(out["detail"]).split(".")[0])
        if not (args.admin_user and args.admin_password):
            print(f"""
  This team gives one agent {", ".join(NEEDS_GRANT)}, which an ordinary
  account may not grant. That is the capability policy working, not a bug.

  Two ways on:

    1. Let an admin widen it for this account — re-run with
         python scripts/demo_team.py --admin-user <you> --admin-password <pw>
       (the first account ever created on this instance is the admin)

    2. Build the team without it — re-run with
         python scripts/demo_team.py --no-code
       The calculator is dropped and data_reader reports figures only.
""")
            return 1
        ok, note = widen_policy(args.base, args.admin_user,
                                args.admin_password, args.user)
        say("policy widened" if ok else "policy unchanged", note)
        if not ok:
            return 1
        out, code = c.call(f"/api/spec/{sid}/confirm", {"spec": TEAM})
    if code != 200:
        print(f"\n  the build was refused ({code}): {out.get('detail')}")
        return 1
    if not out.get("created"):
        print("\n  the spec did not validate:")
        for i in out.get("issues", []):
            print(f"    {i['level']:8} {i['message']}")
        return 1

    team_id = out["team_id"]
    say("team built", f'{TEAM["team_name"]}  ({team_id})')
    say("agents", ", ".join(a["name"] for a in TEAM["sub_agents"]))
    say("on disk", out["built"]["team_dir"])

    warnings = [i for i in out.get("issues", []) if i["level"] == "warning"]
    if warnings:
        print("\n  warnings (the build went ahead anyway):")
        for w in warnings:
            print(f"    - {w['message']}")

    # --- the data -------------------------------------------------------
    if not args.no_upload:
        src = ROOT / "data" / "nour-power"
        files = []
        if src.is_dir():
            files += [(p.name, p.read_bytes()) for p in sorted(src.glob("*.csv"))]
            # Sent with their folder in the path, so this also exercises a
            # folder-shaped upload rather than a flat list of files.
            files += [(f"site-photos/{p.name}", p.read_bytes())
                      for p in sorted((src / "site-photos").glob("*.png"))]
        if files:
            out, code = c.upload(f"/api/teams/{team_id}/workspace", files)
            if code == 200:
                say("workspace", f"{len(out.get('saved', []))} file(s): " +
                    ", ".join(f["name"] for f in out.get("saved", [])))
            else:
                say("workspace", f"upload failed ({code}): {out.get('detail')}")
        else:
            say("workspace", f"no CSVs found in {src}")

    print(f"""
  Open {args.base} and sign in as {args.user}.
  The team is on the Run tab. Something to ask it:

    Give me the October board pack. I want subscriber growth,
    collection rate, cost per kWh, whether any site looks off,
    and what moved in the market.

  Three meter photos are in site-photos/. Two are readable; the
  Achrafieh one is too dark and blurred, and the field auditor is
  meant to say so rather than guess a number.
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
