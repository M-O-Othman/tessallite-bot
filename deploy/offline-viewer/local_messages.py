"""Search the captured fleet and keep private messages and review marks outside it."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from fastapi.responses import JSONResponse
from tessallite_bot import operations


def answer(message, data):
    query = message.casefold()
    issues = [a for a in data["attention"] if a["kind"] in ("failed", "blocked")]
    for issue in issues:
        job = issue["job"]
        if str(job["id"]).casefold() in query or (job.get("branch") and job["branch"].casefold() in query):
            return "\n".join(filter(None, [job.get("branch"), job.get("purpose"), job.get("machine"),
                                           issue.get("reason") or issue.get("text")]))
    rows = data.get("loop", [])
    for row in rows:
        if row["branch"] and row["branch"].casefold() in query:
            return " · ".join(filter(None, [row["branch"], row.get("bot"), row.get("line"), row.get("updated")]))
    if any(word in query for word in ("failed", "blocked", "issue", "failure", "inbox")):
        return "\n".join([f"{len(issues)} failed or blocked jobs"] + [
            f"{a['job'].get('branch') or a['job']['id']} · {a.get('reason') or a.get('text')}" for a in issues
        ])
    if "wait" in query:
        waiting = [r for r in rows if r["tone"] == "waiting"]
        return "\n".join([f"{len(waiting)} waiting"] + [f"{r['branch']} · {r['line']}" for r in waiting])
    for group, term in (("machines", "machine"), ("bots", "agent")):
        matches = []
        for item in data[group]:
            name = item["name"]
            if name.casefold() in query or term in query or (term == "agent" and "bot" in query):
                state = item.get("status") or f"{len(item.get('jobs', []))} jobs"
                matches.append(" · ".join(filter(None, [name, item.get("machine"), state])))
        if matches:
            return "\n".join(matches)
    if any(term in query for term in ("status", "summary", "overview", "working", "running")):
        return (f"{len(data['machines'])} machines · {len(data['bots'])} agents · "
                f"{sum(r['tone']=='waiting' for r in rows)} waiting · {len(issues)} failed or blocked jobs")
    return ("Saved locally. I can look up status, agents, machines, waiting branches and failed jobs. "
            "This snapshot cannot run work or contact the Chief of Staff.")


class LocalMessages:
    def __init__(self, path, coordinator):
        self.path = path
        self.coord = coordinator
        self.offset = coordinator.db.execute("SELECT coalesce(max(id),0) FROM conversation_entries").fetchone()[0]
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, project TEXT, "
                       "kind TEXT, text TEXT, utc TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS reviewed (job TEXT PRIMARY KEY)")

    def conversation(self, data, project, after):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT id+? AS id,kind,text,utc FROM messages "
                              "WHERE id>? AND (?='' OR project=?) ORDER BY id",
                              (self.offset, after-self.offset, project, project))
            data["entries"].extend(dict(row) for row in rows)
        data["pending"] = False
        return data

    def fleet(self, data):
        with closing(sqlite3.connect(self.path)) as db:
            reviewed = {r[0] for r in db.execute("SELECT job FROM reviewed")}
        return {**data, "attention": [
            {**a, "reviewed": str(a["job"]["id"]) in reviewed}
            if a["kind"] in ("failed", "blocked") else a for a in data["attention"]
        ]}

    async def write(self, request):
        if request.headers.get("origin") != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Use the local viewer."}, status_code=403)
        payload = await request.json()
        project = payload.get("project") or ""
        if project and project not in self.coord.config.repositories:
            return JSONResponse({"detail": "Unknown project"}, status_code=404)
        fleet = operations.summary(self.coord, project or None, live=True)
        if request.url.path == "/api/conversation":
            message = str(payload.get("message") or "").strip()
            if not message:
                return JSONResponse({"detail": "Enter a question."}, status_code=400)
            reply = answer(message, fleet)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.executemany("INSERT INTO messages(project,kind,text,utc) VALUES(?,?,?,?)",
                               [(project, kind, text, datetime.now(timezone.utc).isoformat())
                                for kind, text in (("owner", message), ("snapshot", reply))])
        else:
            valid = {str(a["job"]["id"]) for a in fleet["attention"] if a["kind"] in ("failed", "blocked")}
            jobs = payload.get("jobs", [])
            if not jobs or any(str(job) not in valid for job in jobs):
                return JSONResponse({"detail": "Unknown job"}, status_code=400)
            sql = "INSERT OR IGNORE INTO reviewed VALUES(?)" if payload.get("reviewed") else "DELETE FROM reviewed WHERE job=?"
            with closing(sqlite3.connect(self.path)) as db, db:
                db.executemany(sql, [(str(job),) for job in jobs])
        return JSONResponse({"saved": True})
