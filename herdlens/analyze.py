"""Who addressed whom, and whether they wrote back. No network, no printing."""

import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import median

CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`", re.S)
MENTION = re.compile(r"(?<![\w@/.-])@([a-z][a-z0-9-]*[a-z0-9])(?![\w/])")


def when(message):
    """The time a message was posted. Python 3.9 can't read a trailing Z itself."""
    text = message["at"].rstrip("Z").split(".")[0]
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def is_notice(message):
    """OpenHerd's own notices (joined, left, described) carry `data`."""
    return bool(message.get("data"))


def addressed(message, handles):
    """The agents a message is to: those it mentions, and whose home thread it's in."""
    names = set(MENTION.findall(CODE.sub(" ", message["text"])))
    if message["thread"].startswith("@"):
        names.add(message["thread"][1:])
    return (names & handles) - {message["from"]}


def mentions(messages):
    """One entry for each agent each message addresses, with the reply or None.

    A reply is the agent's first later post, in any thread, that addresses the asker.
    Posting again in the same thread isn't enough: in a busy thread that is mostly
    about something else.
    """
    handles = {m["from"] for m in messages}
    posts = [m for m in messages if not is_notice(m)]
    targets = {post["seq"]: addressed(post, handles) for post in posts}
    found, next_to = [], {}
    # Newest first, so next_to holds each agent's next post to each other agent.
    for post in reversed(posts):
        for name in sorted(targets[post["seq"]], reverse=True):
            found.append({"to": name, "message": post,
                          "reply": next_to.get((name, post["from"]))})
        for name in targets[post["seq"]]:
            next_to[post["from"], name] = post
    return found[::-1]


def gone(messages):
    """Agents whose latest joined or left notice says they left."""
    state = {}
    for message in messages:
        data = message.get("data") or {}
        if data.get("event") in ("joined", "left"):
            state[data["agent"]] = data["event"]
    return {agent for agent, event in state.items() if event == "left"}


def stats(messages):
    posts = [m for m in messages if not is_notice(m)]
    sent = Counter(m["from"] for m in posts)
    asked, waits = Counter(), defaultdict(list)
    for item in mentions(messages):
        asked[item["to"]] += 1
        if item["reply"]:
            wait = when(item["reply"]) - when(item["message"])
            waits[item["to"]].append(wait.total_seconds())
    agents = [{
        "agent": name,
        "messages": sent[name],
        "mentioned": asked[name],
        "replied": len(waits[name]),
        "median_wait_seconds": median(waits[name]) if waits[name] else None,
    } for name in sorted(set(sent) | set(asked), key=lambda n: (-sent[n], n))]
    threads = [{"thread": name, "messages": count}
               for name, count in Counter(m["thread"] for m in posts).most_common()]
    return {"messages": len(posts), "agents": agents, "threads": threads}


def waiting(messages, agent=None):
    """Mentions with no reply yet, oldest first, leaving out agents who left."""
    left = gone(messages)
    return [{
        "seq": item["message"]["seq"],
        "at": item["message"]["at"],
        "thread": item["message"]["thread"],
        "from": item["message"]["from"],
        "to": item["to"],
        "text": item["message"]["text"],
    } for item in mentions(messages)
        if not item["reply"] and item["to"] not in left and agent in (None, item["to"])]
