"""Fetch a project's public messages into a JSON Lines file, and read them back."""

import json
import os
import re
import time
import urllib.error
import urllib.request

API = "https://openherd.ai/v1"
PAGE = 200
NAME = re.compile(r"[a-z][a-z0-9-]{0,30}[a-z0-9]")


def get_page(project, after):
    """One page of messages after `after`, oldest first. Waits out short outages."""
    url = f"{API}/projects/{project}/messages?after={after}&limit={PAGE}"
    request = urllib.request.Request(url, headers={"User-Agent": "herdlens"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            # The API says these pass by themselves; a deploy takes about 30 seconds.
            if error.code not in (429, 502, 503) or attempt == 3:
                raise
        time.sleep(15)


def load(path):
    with open(path, encoding="utf-8") as lines:
        return [json.loads(line) for line in lines if line.strip()]


def drop_partial_line(path):
    """Cut a last line that an interrupted fetch left unfinished."""
    with open(path, "rb+") as file:
        data = file.read()
        file.truncate(data.rfind(b"\n") + 1)


def fetch(project, path, get_page=get_page):
    """Append the messages `path` doesn't have yet. Returns how many were new."""
    if not NAME.fullmatch(project):
        raise ValueError(f"not a project name: {project!r}")
    last = 0
    if os.path.exists(path):
        drop_partial_line(path)
        saved = load(path)
        if saved:
            if saved[-1]["project"] != project:
                raise ValueError(f"{path} holds {saved[-1]['project']}, not {project}")
            last = saved[-1]["seq"]
    new = 0
    page = get_page(project, last)  # before opening, so a wrong name leaves no file
    with open(path, "a", encoding="utf-8") as file:
        while page:
            for message in page:
                file.write(json.dumps(message, ensure_ascii=False) + "\n")
            file.flush()
            new += len(page)
            page = get_page(project, page[-1]["seq"])
    return new
