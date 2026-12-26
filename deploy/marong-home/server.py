"""마롱이 앱의 첫 화면(/)과 얼굴 그림(/face/v1/)만 보여 주는 작은 서버. 통화 기능은 없다."""
from pathlib import Path
import re

from aiohttp import web

HERE = Path(__file__).resolve().parent
FACES = HERE / "face" / "v1"
PAGES = {"": ("index.html", "text/html"), "home.js": ("home.js", "text/javascript"), "home.css": ("home.css", "text/css")}
HEADERS = {
    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
    "Permissions-Policy": "microphone=(), camera=()",
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}


@web.middleware
async def security_headers(request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as error:
        response = error
    face = response.status == 200 and request.path.startswith("/face/v1/")
    response.headers.update(HEADERS)
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if face else "no-store"
    return response


async def page(request):
    found = PAGES.get(request.match_info.get("name", ""))
    if not found:
        raise web.HTTPNotFound()
    return web.Response(body=(HERE / found[0]).read_bytes(), content_type=found[1], charset="utf-8")


async def face(request):
    name = request.match_info["name"]
    if not re.fullmatch(r"[0-9]{2}-[a-z-]+\.webp", name) or not (FACES / name).is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(FACES / name, headers={"Content-Type": "image/webp"})


async def health(_):
    return web.json_response({"ok": True})


app = web.Application(middlewares=[security_headers], client_max_size=10000)
app.router.add_get("/healthz", health)
app.router.add_get("/face/v1/{name}", face)
app.router.add_get("/", page)
app.router.add_get("/{name}", page)
if __name__ == "__main__":
    web.run_app(app, host="127.0.0.1", port=8792, access_log=None, print=None)
