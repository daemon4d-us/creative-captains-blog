#!/usr/bin/env python3
"""Create or update a Ghost post from posts/<slug>/post.html through the Admin API.

Usage: GHOST_ADMIN_API_KEY=<id>:<secret> scripts/publish-post.py <slug> "<title>" [--draft]
       [--excerpt "..."] [--tag name ...]

Images named in post.html as {{name}} are uploaded from posts/<slug>/<name>.png (or .jpg).
The first uploaded image also becomes the social-share image. An existing post with the
same slug is updated in place. GHOST_URL defaults to https://blog.creativecaptains.com.
"""
import argparse, base64, hashlib, hmac, json, mimetypes, os, pathlib, re, sys, time, urllib.error, urllib.request, uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = os.environ.get("GHOST_URL", "https://blog.creativecaptains.com").rstrip("/")
API = URL + "/ghost/api/admin"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def token() -> str:
    key = os.environ.get("GHOST_ADMIN_API_KEY", "")
    if ":" not in key:
        sys.exit("Set GHOST_ADMIN_API_KEY to the Admin API key of a Ghost custom integration (id:secret).")
    kid, secret = key.split(":", 1)
    now = int(time.time())
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": kid}).encode())
    body = b64(json.dumps({"iat": now, "exp": now + 300, "aud": "/admin/"}).encode())
    sig = hmac.new(bytes.fromhex(secret), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b64(sig)}"


def call(method: str, path: str, data: bytes | None = None, ctype: str = "application/json"):
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", "Ghost " + token())
    req.add_header("Accept-Version", "v6.0")
    if data is not None:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path} failed: HTTP {e.code} {e.read().decode()[:500]}")


def upload(path: pathlib.Path) -> str:
    boundary = uuid.uuid4().hex
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return call("POST", "/images/upload/", body, f"multipart/form-data; boundary={boundary}")["images"][0]["url"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("title")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--excerpt")
    ap.add_argument("--tag", action="append", default=[])
    a = ap.parse_args()

    folder = ROOT / "posts" / a.slug
    html = (folder / "post.html").read_text()
    first = None
    for name in dict.fromkeys(re.findall(r"\{\{(\w[\w-]*)\}\}", html)):
        src = next((p for p in (folder / f"{name}.png", folder / f"{name}.jpg") if p.exists()), None)
        if src is None:
            sys.exit(f"posts/{a.slug}/{name}.png not found")
        url = upload(src)
        first = first or url
        html = html.replace("{{" + name + "}}", url)

    post = {"title": a.title, "slug": a.slug, "html": html, "status": "draft" if a.draft else "published"}
    if a.excerpt:
        post["custom_excerpt"] = a.excerpt
    if a.tag:
        post["tags"] = [{"name": t} for t in a.tag]
    if first:
        post["og_image"] = first
        post["twitter_image"] = first

    existing = call("GET", f"/posts/?filter=slug:{a.slug}&fields=id,updated_at&limit=1")["posts"]
    if existing:
        post["updated_at"] = existing[0]["updated_at"]
        out = call("PUT", f"/posts/{existing[0]['id']}/?source=html", json.dumps({"posts": [post]}).encode())
    else:
        out = call("POST", "/posts/?source=html", json.dumps({"posts": [post]}).encode())
    p = out["posts"][0]
    print(p["status"], p["url"])


if __name__ == "__main__":
    main()
