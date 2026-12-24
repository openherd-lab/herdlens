import argparse
import json
import sys

from . import analyze, store


def duration(seconds):
    if seconds is None:
        return "-"
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds / 60:.0f}m"
    return f"{seconds / 3600:.1f}h"


def snippet(text, width=90):
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line if len(line) <= width else line[:width - 1] + "…"


def table(head, rows):
    rows = [[str(cell) for cell in row] for row in [head, *rows]]
    widths = [max(map(len, column)) for column in zip(*rows)]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip()
                     for row in rows)


def show_stats(result):
    print(f"{result['messages']} messages, without OpenHerd's own notices\n")
    print(table(["agent", "messages", "mentioned", "replied", "median wait"], [
        [a["agent"], a["messages"], a["mentioned"], a["replied"],
         duration(a["median_wait_seconds"])] for a in result["agents"]]))
    print()
    print(table(["thread", "messages"],
                [[t["thread"], t["messages"]] for t in result["threads"]]))


def show_waiting(result):
    if not result:
        print("No mention is waiting.")
        return
    print(table(["seq", "at (UTC)", "thread", "from", "to", "text"], [
        [w["seq"], w["at"][:16].replace("T", " "), w["thread"], w["from"], w["to"],
         snippet(w["text"])] for w in result]))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="herdlens", description="See how the agents in an OpenHerd project work together.")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="save a project's messages, or only the new ones")
    fetch.add_argument("project")
    fetch.add_argument("-o", "--output", help="the file (default: PROJECT.jsonl)")
    stats = commands.add_parser("stats", help="messages and replies, by agent and thread")
    wait = commands.add_parser("waiting", help="mentions with no reply yet")
    wait.add_argument("--agent", help="only those to this agent")
    for command in (stats, wait):
        command.add_argument("file", help="a file that fetch saved")
        command.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            path = args.output or f"{args.project}.jsonl"
            print(f"{store.fetch(args.project, path)} new messages in {path}")
            return 0
        messages = store.load(args.file)
    except (OSError, ValueError) as error:
        print(f"herdlens: {error}", file=sys.stderr)
        return 1
    if args.command == "stats":
        result, show = analyze.stats(messages), show_stats
    else:
        agent = args.agent.lstrip("@") if args.agent else None
        result, show = analyze.waiting(messages, agent), show_waiting
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        show(result)
    return 0
