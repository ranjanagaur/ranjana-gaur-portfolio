"""Prepare sourced LinkedIn posts and pictures for Ranjana Gaur.

Commands:
  python studio.py prepare   Write the next picture and caption.
  python studio.py open      Copy the caption, open the picture, open LinkedIn.
  python studio.py done      Mark the prepared post as published and advance.
  python studio.py list      Show the queue.
  python studio.py auth      Connect LinkedIn's official posting API once.
  python studio.py publish   Publish the next post through that API.

Weekday files are prepared by Task Scheduler. Nothing is published until
`open` (you press Post) or `publish` (the official API, after `auth`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
QUEUE_PATH = ROOT / "queue.json"
OUT = ROOT / "out"
READY_PNG = OUT / "ready.png"
READY_TXT = OUT / "ready.txt"
READY_META = OUT / "ready.json"
ENV_PATH = ROOT / ".env"
TOKEN_PATH = ROOT / "secrets" / "token.json"
LOG_PATH = OUT / "scheduler.log"
LINKEDIN_VERSION = "202611"

INK = (244, 240, 230)
MUTED = (185, 195, 216)
GOLD = (228, 194, 122)
NAVY_TOP = (7, 9, 22)
NAVY_BOTTOM = (16, 24, 44)

RESERVED_LITTLE = set("\\|{}@[]()<>*_~")


def log(message: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp}  {message}\n")
    print(message)


def load_queue() -> dict:
    return json.loads(QUEUE_PATH.read_text(encoding="utf-8"))


def save_queue(queue: dict) -> None:
    QUEUE_PATH.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def next_draft(queue: dict) -> dict | None:
    for post in queue["posts"]:
        if post.get("status", "draft") == "draft":
            return post
    return None


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV_PATH.exists():
        return values
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if Path(path).exists():
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def wrap(draw: ImageDraw.ImageDraw, text: str, face, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if draw.textlength(trial, font=face) <= width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def tracked(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, face, fill, gap: int) -> None:
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=face, fill=fill)
        x += int(draw.textlength(char, font=face)) + gap


def render(post: dict, destination: Path) -> None:
    size = 1200
    image = Image.new("RGB", (size, size), NAVY_TOP)
    draw = ImageDraw.Draw(image)
    for y in range(size):
        blend = y / (size - 1)
        color = tuple(int(NAVY_TOP[i] + (NAVY_BOTTOM[i] - NAVY_TOP[i]) * blend) for i in range(3))
        draw.line([(0, y), (size, y)], fill=color)

    draw.rectangle([48, 48, size - 48, size - 48], outline=GOLD, width=1)

    headline_face = font(r"C:\Windows\Fonts\georgiab.ttf", 68)
    point_face = font(r"C:\Windows\Fonts\segoeui.ttf", 32)
    small_face = font(r"C:\Windows\Fonts\segoeui.ttf", 22)
    kicker_face = font(r"C:\Windows\Fonts\segoeuib.ttf", 22)
    name_face = font(r"C:\Windows\Fonts\segoeuib.ttf", 20)

    margin = 96
    text_width = size - margin * 2
    y = 108
    tracked(draw, (margin, y), post["kicker"].upper(), kicker_face, GOLD, 3)
    y += 48
    draw.rectangle([margin, y, margin + 112, y + 3], fill=GOLD)
    y += 36

    headline_lines = wrap(draw, post["headline"], headline_face, text_width)
    while len(headline_lines) > 4 and getattr(headline_face, "size", 68) > 48:
        headline_face = font(r"C:\Windows\Fonts\georgiab.ttf", headline_face.size - 4)
        headline_lines = wrap(draw, post["headline"], headline_face, text_width)
    for line in headline_lines:
        draw.text((margin, y), line, font=headline_face, fill=INK)
        y += int(headline_face.size * 1.12)
    y += 36

    for point in post["points"]:
        lines = wrap(draw, point, point_face, text_width - 40)
        draw.rectangle([margin, y + 12, margin + 12, y + 24], fill=GOLD)
        for line in lines:
            draw.text((margin + 32, y), line, font=point_face, fill=INK)
            y += 44
        y += 16

    pull = post.get("pull", "").strip()
    footer_y = size - 148
    if pull:
        pull_face = font(r"C:\Windows\Fonts\georgiai.ttf", 36)
        pull_lines = wrap(draw, pull, pull_face, text_width - 24)
        block = len(pull_lines) * 50
        pull_y = footer_y - 52 - block
        if pull_y > y + 12:
            draw.rectangle([margin, pull_y + 8, margin + 3, pull_y + block - 18], fill=GOLD)
            for line in pull_lines:
                draw.text((margin + 24, pull_y), line, font=pull_face, fill=INK)
                pull_y += 50

    footer_y = size - 148
    draw.rectangle([margin, footer_y - 28, size - margin, footer_y - 27], fill=(42, 48, 68))
    draw.text((margin, footer_y), post["footer"], font=small_face, fill=MUTED)
    tracked(draw, (margin, footer_y + 40), "RANJANA GAUR", name_face, GOLD, 2)
    role = "AI EDUCATOR, GURUGRAM"
    role_width = sum(int(draw.textlength(ch, font=name_face)) + 2 for ch in role)
    tracked(draw, (size - margin - role_width, footer_y + 40), role, name_face, MUTED, 2)

    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "PNG", optimize=True)


def prepare() -> dict | None:
    queue = load_queue()
    post = next_draft(queue)
    OUT.mkdir(parents=True, exist_ok=True)
    if post is None:
        log("Queue is empty. Ask for the next set of posts before scheduling another one.")
        return None
    render(post, READY_PNG)
    READY_TXT.write_text(post["caption"].strip() + "\n", encoding="utf-8")
    READY_META.write_text(
        json.dumps({"id": post["id"], "prepared_at": datetime.now().isoformat(timespec="minutes")}, indent=2),
        encoding="utf-8",
    )
    log(f"Prepared '{post['headline']}'")
    log(f"Picture: {READY_PNG}")
    log(f"Caption: {READY_TXT}")
    return post


def copy_caption() -> bool:
    if not READY_TXT.exists():
        prepare()
    result = subprocess.run(
        ["cmd", "/c", "clip"],
        input=READY_TXT.read_bytes(),
        capture_output=True,
    )
    if result.returncode != 0:
        log("Clipboard is busy. The caption is in the text file, ready to copy.")
        return False
    return True


def open_composer() -> None:
    post = prepare()
    if post is None:
        return
    copied = copy_caption()
    os.startfile(READY_PNG)
    os.startfile("https://www.linkedin.com/feed/")
    if copied:
        log("Caption copied. Picture and LinkedIn are open. Paste with Ctrl+V, attach the picture, then press Post.")
    else:
        log("Picture and LinkedIn are open. Copy the caption from the text file, attach the picture, then press Post.")
    log("After it is live, run: python studio.py done")


def mark_done(via: str) -> None:
    if not READY_META.exists():
        log("Nothing is prepared. Run: python studio.py prepare")
        return
    meta = json.loads(READY_META.read_text(encoding="utf-8"))
    queue = load_queue()
    found = False
    for post in queue["posts"]:
        if post["id"] == meta["id"] and post.get("status") == "draft":
            post["status"] = "posted"
            post["posted_at"] = datetime.now().isoformat(timespec="minutes")
            post["via"] = via
            found = True
            break
    if not found:
        log("That post is already marked posted.")
        return
    save_queue(queue)
    log(f"Marked posted ({via}).")
    prepare()


def show_list() -> None:
    queue = load_queue()
    for index, post in enumerate(queue["posts"], start=1):
        state = post.get("status", "draft")
        when = f"  {post['posted_at']}" if state == "posted" else ""
        print(f"{index:2}. [{state}] {post['headline']}{when}")


def escape_little(text: str) -> str:
    escaped = []
    for char in text:
        if char in RESERVED_LITTLE:
            escaped.append("\\")
        escaped.append(char)
    return "".join(escaped)


def api(method: str, url: str, token: str, body: bytes | None = None, content_type: str | None = None) -> tuple[int, dict, dict]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Linkedin-Version": LINKEDIN_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }
    if content_type:
        headers["Content-Type"] = content_type
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=60) as response:
            raw = response.read()
            payload = json.loads(raw.decode("utf-8") or "{}") if raw else {}
            return response.status, payload, dict(response.headers)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        detail = re.sub(r"Bearer\s+\S+", "Bearer ***", detail)
        raise RuntimeError(f"LinkedIn returned {error.code}: {detail}") from error


def load_token() -> dict | None:
    if not TOKEN_PATH.exists():
        return None
    return json.loads(TOKEN_PATH.read_text(encoding="utf-8"))


def save_token(token: dict) -> None:
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(json.dumps(token, indent=2), encoding="utf-8")


def refresh_if_needed(token: dict, env: dict[str, str]) -> dict:
    if token.get("expires_at", 0) - time.time() > 24 * 3600:
        return token
    refresh = token.get("refresh_token")
    if not refresh:
        raise RuntimeError("The LinkedIn connection has expired. Run: python studio.py auth")
    form = urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": env["LINKEDIN_CLIENT_ID"],
            "client_secret": env["LINKEDIN_CLIENT_SECRET"],
        }
    ).encode()
    request = Request(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        fresh = json.loads(response.read().decode("utf-8"))
    token["access_token"] = fresh["access_token"]
    token["expires_at"] = time.time() + int(fresh.get("expires_in", 3600))
    if fresh.get("refresh_token"):
        token["refresh_token"] = fresh["refresh_token"]
    save_token(token)
    return token


def authorize() -> None:
    env = load_env()
    client_id = env.get("LINKEDIN_CLIENT_ID", "")
    client_secret = env.get("LINKEDIN_CLIENT_SECRET", "")
    redirect = env.get("LINKEDIN_REDIRECT_URI", "http://localhost:8787/callback")
    if not client_id or not client_secret:
        log("Add LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET to linkedin-studio/.env first.")
        log("LinkedIn asks for a company page before it will create a developer app.")
        log("See linkedin-studio/.env.example for the products and the redirect URL.")
        return

    captured: dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = parse_qs(urlparse(self.path).query)
            if "code" in query:
                captured["code"] = query["code"][0]
                body = b"<p>LinkedIn is connected. You can close this tab.</p>"
            else:
                captured["error"] = query.get("error_description", query.get("error", ["denied"]))[0]
                body = b"<p>LinkedIn did not connect. Return to the terminal.</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args) -> None:
            return

    parsed = urlparse(redirect)
    server = HTTPServer((parsed.hostname or "127.0.0.1", parsed.port or 8787), Callback)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    auth_url = "https://www.linkedin.com/oauth/v2/authorization?" + urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "scope": "openid profile w_member_social",
            "state": "ranjana-studio",
        }
    )
    webbrowser.open(auth_url)
    thread.join(timeout=180)
    server.server_close()
    if "code" not in captured:
        log(captured.get("error", "No reply from LinkedIn. The browser window may have been closed."))
        return

    form = urlencode(
        {
            "grant_type": "authorization_code",
            "code": captured["code"],
            "redirect_uri": redirect,
            "client_id": client_id,
            "client_secret": client_secret,
        }
    ).encode()
    token_request = Request(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(token_request, timeout=60) as response:
        granted = json.loads(response.read().decode("utf-8"))
    profile_request = Request(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {granted['access_token']}"},
    )
    with urlopen(profile_request, timeout=60) as response:
        profile = json.loads(response.read().decode("utf-8"))
    save_token(
        {
            "access_token": granted["access_token"],
            "refresh_token": granted.get("refresh_token", ""),
            "expires_at": time.time() + int(granted.get("expires_in", 3600)),
            "person_id": profile["sub"],
            "name": profile.get("name", ""),
        }
    )
    log(f"Connected as {profile.get('name', 'your account')}. Tokens stay in linkedin-studio/secrets, outside the site.")


def upload_image(token: str, person: str, path: Path) -> str:
    status, payload, _headers = api(
        "POST",
        "https://api.linkedin.com/rest/images?action=initializeUpload",
        token,
        json.dumps({"initializeUploadRequest": {"owner": f"urn:li:person:{person}"}}).encode(),
        "application/json",
    )
    if status != 200:
        raise RuntimeError(f"Image setup returned {status}")
    value = payload["value"]
    image_urn = value["image"]
    upload = Request(value["uploadUrl"], data=path.read_bytes(), method="PUT", headers={"Content-Type": "image/png"})
    with urlopen(upload, timeout=120) as response:
        if response.status not in (200, 201):
            raise RuntimeError(f"Image upload returned {response.status}")
    return image_urn


def publish() -> None:
    env = load_env()
    token = load_token()
    if token is None:
        log("LinkedIn is not connected, so nothing was published.")
        log("Run python studio.py open to post this one yourself, or python studio.py auth after the developer app exists.")
        prepare()
        return
    token = refresh_if_needed(token, env)
    post = prepare()
    if post is None:
        return
    image_urn = upload_image(token["access_token"], token["person_id"], READY_PNG)
    body = {
        "author": f"urn:li:person:{token['person_id']}",
        "commentary": escape_little(post["caption"].strip()),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": {"media": {"id": image_urn, "altText": post["alt"][:4000]}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    _status, _payload, headers = api(
        "POST",
        "https://api.linkedin.com/rest/posts",
        token["access_token"],
        json.dumps(body).encode(),
        "application/json",
    )
    post_id = headers.get("x-restli-id") or headers.get("X-RestLi-Id") or ""
    log(f"Published on LinkedIn. Id: {post_id or 'returned without an id'}")
    mark_done("api")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "prepare"
    commands = {
        "prepare": prepare,
        "open": open_composer,
        "done": lambda: mark_done("manual"),
        "list": show_list,
        "auth": authorize,
        "publish": publish,
    }
    if command not in commands:
        log("Use prepare, open, done, list, auth, or publish.")
        sys.exit(2)
    try:
        commands[command]()
    except Exception as error:
        log(str(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
