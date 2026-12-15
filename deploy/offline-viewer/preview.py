"""Private single-snapshot viewer. The backup is never opened for writing."""

import json
import os
import shutil
import sys
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

import uvicorn
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from tessallite_bot import config_store, conversation, narrator, operations
from tessallite_bot.config import load_config
from tessallite_bot.config_sections import OperatorConfig
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.web.app import create_app
from local_messages import LocalMessages
from tessallite_bot.web.local_inventory import LocalInventory

if __name__ != "__main__":
    raise SystemExit("Run the offline viewer as a standalone process")

os.umask(0o077)
assets = Path(__file__).resolve().parent
repo = assets.parents[1]
root = Path(os.environ["CAPTURE_DIR"]).resolve(strict=True)
if root.is_relative_to(repo):
    raise SystemExit("Keep private captures outside the repository")
temporary = TemporaryDirectory(dir=root)
folder = Path(temporary.name)
port = int(os.environ["PREVIEW_PORT"])
metadata = json.loads((root / "display.json").read_text())
src = (repo / "deploy/oracle-vm1/config.template.toml").read_text()
src = config_store.replace_table(src, ("paths",), {"state_root": str(folder)})
src = config_store.replace_table(
    src, ("web",), {"background_tick": False, "host": "127.0.0.1", "port": port}
)
path = folder / "template.toml"
path.write_text(src)
cfg = load_config(path)
bots = {}
for name, record in metadata["operators"].items():
    bot = OperatorConfig(
        name=name,
        description="",
        **{
            k: tuple(v) if isinstance(v, list) else v
            for k, v in record.items()
            if k != "roles"
        },
    )
    if record.get("roles"):
        bot = replace(bot, roles=tuple(record["roles"]))
    bots[name] = bot
machines = {
    k: replace(
        v,
        ssh=None,
        ssh_user=None,
        ssh_options=(),
        repo=None,
        local=False,
        enabled=metadata["machines"][k]["enabled"],
        agents=tuple(metadata["machines"][k]["agents"]),
        checkouts={
            project: str(folder / "offline" / k / project)
            for project in metadata["machines"][k]["projects"]
        },
    )
    for k, v in cfg.machines.items()
    if k in metadata["machines"]
}
repositories = {
    k: replace(v, **metadata["repositories"][k])
    for k, v in cfg.repositories.items()
    if k in metadata["repositories"]
}
scenarios = {
    k: replace(
        v,
        **{
            f: tuple(a) if isinstance(a, list) else a
            for f, a in metadata["scenarios"][k].items()
        },
    )
    for k, v in cfg.scenarios.items()
    if k in metadata["scenarios"]
}
cfg = replace(
    cfg,
    operators=bots,
    machines=machines,
    repositories=repositories,
    scenarios=scenarios,
    agents={k: replace(v, defaults_file="") for k, v in cfg.agents.items()},
    chief=replace(cfg.chief, display_name=metadata["chief"]),
    schedules={},
)


# Never follow a copied absolute job path. A missing artifact stays missing.
class Viewer(Coordinator):
    def plan_workplan_path(self, plan):
        return self.plan_dir(plan.id) / "original-workplan.md"

    def job_result(self, job):
        return None

    def _run_remote(self, *args, **kwargs):
        raise RuntimeError("Offline snapshot")

    def _dispatch(self, *args, **kwargs):
        raise RuntimeError("Offline snapshot")


def offline(event, args):
    if event in (
        "socket.connect",
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
    ):
        raise PermissionError("Local snapshot has no execution or outbound access")


sys.addaudithook(offline)
shutil.copyfile(root / "state.sqlite3", cfg.paths.database)
coord = Viewer(cfg)
db = coord.db
latest = db.execute("SELECT max(id), max(utc) FROM events").fetchone()
conversation.state_set(db, narrator.CURSOR, str(latest[0]))
db.commit()
db.execute("PRAGMA query_only=ON")
# The viewer serves a single immutable capture for the life of the process.
operations.summary = lru_cache(maxsize=len(repositories) + 1)(operations.summary)
inventory = LocalInventory(
    root / "environment.sqlite3", coord, operations.summary.cache_clear
)
messages = LocalMessages(inventory.path, coord)
app = create_app(cfg, coord)
app.state.local_inventory = inventory
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
project = os.getenv("PREVIEW_PROJECT", "")
routine = os.getenv("PREVIEW_ROUTINE", "")
builder = "/automation?" + urlencode({"routine": routine}) if routine else "/automation"
static = repo / "automation/tessallite_bot/web/static"


def page(path):
    return path.read_text().replace('href="/automation"', f'href="{builder}"')


index = page(static / "index.html")
index = index.replace(
    "</head>", "<style>" + (assets / "preview.css").read_text() + "</style></head>"
)
index = index.replace("</body>", '<script src="/preview.js"></script></body>')
index = index.replace('<body class="work-app">', '<body class="work-app snapshot">')
allowed = {
    "/api/operations/replay",
    "/api/operations/current",
    "/api/system",
    "/api/projects",
    "/api/chief",
    "/api/conversation",
    "/api/conversation/suggestions",
    "/api/questions",
    "/api/loop/history",
    "/api/tasks/board",
    "/api/routines",
    "/api/scenarios",
}


@app.middleware("http")
async def restrict(request, call_next):
    p = request.url.path
    if p == "/api/settings" or p.startswith("/api/settings/"):
        response = await inventory.handle(request)
        response.headers["Cache-Control"] = "no-store"
        return response
    parts = p.split("/")
    if (len(parts) == 5 and parts[1] == "api" and parts[2] in {"bots","machines","harnesses","tools"}
            and parts[4] == "avatar"):
        if request.method != "GET" and request.headers.get("origin") != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail":"Use the local viewer."},status_code=403)
        return await call_next(request)
    if request.method == "POST" and p in {"/api/conversation", "/api/local/review"}:
        return await messages.write(request)
    if request.method != "GET":
        return JSONResponse(
            {"detail": "Read-only VM1 snapshot. No action was submitted."},
            status_code=405,
        )
    if p == "/":
        if project and not request.url.query:
            return RedirectResponse("/?" + urlencode({"project": project}))
        response = HTMLResponse(index)
    elif p == "/settings":
        response = HTMLResponse(page(assets / "setup.html"))
    elif p == "/automation":
        response = HTMLResponse(
            (static / "automation.html")
            .read_text()
            .replace(
                'class="admin automation-page"',
                'class="admin automation-page draft-only"',
            )
        )
    elif p == "/preview.js":
        from fastapi.responses import Response

        response = Response(
            (assets / "preview.js").read_text(), media_type="application/javascript"
        )
    elif p == "/api/operations" and request.query_params.get("live") != "true":
        return JSONResponse({"detail": "Use the snapshot Fleet view"}, status_code=403)
    elif (
        p in allowed
        or p == "/api/operations"
        or p.startswith(("/static/", "/api/chat/plan/"))
    ):
        response = await call_next(request)
    else:
        return JSONResponse(
            {"detail": "Unavailable in this database snapshot."}, status_code=403
        )
    if response.status_code == 200 and p in {"/api/operations", "/api/conversation"}:
        data = json.loads(b"".join([part async for part in response.body_iterator]))
        params = request.query_params
        if p == "/api/operations":
            data = messages.fleet(data)
        elif params.get("archived") != "true":
            data = messages.conversation(data, params.get("project", ""), int(params.get("after", 0)))
        response = JSONResponse(data)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
    )
    return response


try:
    uvicorn.run(app, host=cfg.web.host, port=port, lifespan="off", access_log=False)
finally:
    db.close()
    temporary.cleanup()
