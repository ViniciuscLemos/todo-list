import argparse
import calendar
import json
import re
import os
import sys
from datetime import date, datetime, timedelta

# saved next to the script; TODO_FILE is there to change the path in tests
FILE = os.environ.get(
    "TODO_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "tasks.json"),
)

PRIORITIES = ("low", "medium", "high")
PRIORITY_ICONS = {"low": "🟢", "medium": "🟡", "high": "🔴"}
DATE_FORMAT = "%Y-%m-%d %H:%M"
DUE_FORMAT = "%Y-%m-%d"



def _normalize(task):
    # tasks from the first version only had name and done
    task.setdefault("done", False)
    task.setdefault("priority", "medium")
    task.setdefault("created_at", None)
    task.setdefault("done_at", None)
    task.setdefault("due", None)
    task.setdefault("every", None)
    return task


def load_tasks(path=None):
    path = path or FILE
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # valid JSON in the wrong shape (someone edited it by hand, for example) also counts as corrupted
        if not isinstance(data, list) or not all(isinstance(t, dict) and "name" in t for t in data):
            raise ValueError("unexpected format")
        return [_normalize(t) for t in data]
    except (ValueError, OSError):
        # corrupted file: keep a copy and start from scratch
        backup = path + ".corrupted"
        os.replace(path, backup)
        print(f"  ⚠️  Invalid tasks file. A copy was saved to {backup}.")
        return []


def save_tasks(tasks, path=None):
    path = path or FILE
    # write to a temp file and swap, so the file isn't left half written if the program crashes
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)
    os.replace(temp, path)



def _now():
    return datetime.now().strftime(DATE_FORMAT)


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def parse_due(text):
    """YYYY-MM-DD, today, tomorrow, a weekday (fri, friday), +N (days from now), +Nw
    (weeks from now) or "next week" (the coming Monday). "none" gives "", which edit
    uses to clear it."""
    clean = text.strip().lower()
    if clean in ("none", "-"):
        return ""
    today = date.today()
    if clean == "today":
        return today.strftime(DUE_FORMAT)
    if clean == "tomorrow":
        return (today + timedelta(days=1)).strftime(DUE_FORMAT)
    if clean == "next week":
        return (today + timedelta(days=7 - today.weekday())).strftime(DUE_FORMAT)
    # "fri" or "friday" is the next one; saying it on a friday means a week from today,
    # since "today" already exists for today
    day = next((i for i, name in enumerate(WEEKDAYS) if len(clean) >= 3 and name.startswith(clean)), None)
    if day is not None:
        ahead = (day - today.weekday()) % 7 or 7
        return (today + timedelta(days=ahead)).strftime(DUE_FORMAT)
    try:
        if clean.startswith("+") and clean.endswith("w"):
            return (today + timedelta(weeks=int(clean[1:-1]))).strftime(DUE_FORMAT)
        if clean.startswith("+"):
            return (today + timedelta(days=int(clean[1:]))).strftime(DUE_FORMAT)
        return datetime.strptime(clean, DUE_FORMAT).strftime(DUE_FORMAT)
    except ValueError:
        raise ValueError("Due date must be YYYY-MM-DD, today, tomorrow, a weekday, next week, "
                         "+N days or +Nw weeks.") from None


def due_arg(text):
    # argparse only shows the message of an ArgumentTypeError
    try:
        return parse_due(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


EVERY = ("day", "week", "month")


def next_due(due, every, day_of_month=None):
    """The due date after this one. A monthly task keeps its day: one due on the 31st is due
    on the 30th in a short month and back on the 31st after it, instead of sliding to the 28th."""
    current = datetime.strptime(due, DUE_FORMAT).date()
    if every == "day":
        return (current + timedelta(days=1)).strftime(DUE_FORMAT)
    if every == "week":
        return (current + timedelta(weeks=1)).strftime(DUE_FORMAT)
    year, month = current.year + current.month // 12, current.month % 12 + 1
    day = min(day_of_month or current.day, calendar.monthrange(year, month)[1])
    return date(year, month, day).strftime(DUE_FORMAT)


def every_arg(text):
    clean = text.strip().lower()
    if clean == "none":
        return ""
    if clean not in EVERY:
        raise argparse.ArgumentTypeError("use day, week or month (or none to stop repeating)")
    return clean


def create_task(tasks, name, priority="medium", due=None, every=None):
    name = name.strip()
    if not name:
        raise ValueError("Name can't be empty.")
    if priority not in PRIORITIES:
        raise ValueError("Priority must be: low, medium or high.")
    task = {
        "name": name,
        "done": False,
        "priority": priority,
        "created_at": _now(),
        "done_at": None,
        "due": due or None,
        "every": None,
    }
    if every:
        _repeat(task, every)
    tasks.append(task)
    return task


def _repeat(task, every):
    # a repeating task needs a date to count from; without one it starts today
    task["due"] = task["due"] or date.today().strftime(DUE_FORMAT)
    task["every"] = every
    task["day_of_month"] = int(task["due"][8:10])


def get_task(tasks, number):
    """Takes the number shown to the user (starts at 1)."""
    if not 1 <= number <= len(tasks):
        raise IndexError("Invalid number.")
    return tasks[number - 1]


def complete(tasks, number):
    task = get_task(tasks, number)
    if task["done"]:
        raise ValueError("Task is already done.")
    task["done"] = True
    task["done_at"] = _now()
    if task.get("every") and task.get("due"):
        # the next one goes on the list as a new task, so this one keeps its done date
        follow = create_task(tasks, task["name"], task["priority"],
                             next_due(task["due"], task["every"], task.get("day_of_month")))
        follow["every"] = task["every"]
        follow["day_of_month"] = task.get("day_of_month")
        task["followed_by"] = follow["due"]
    return task


def reopen(tasks, number):
    task = get_task(tasks, number)
    if not task["done"]:
        raise ValueError("Task isn't done yet.")
    task["done"] = False
    task["done_at"] = None
    return task


def edit(tasks, number, name=None, priority=None, due=None, every=None):
    """None leaves the field as it is; due="" removes the due date, every="" stops repeating."""
    task = get_task(tasks, number)
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("Name can't be empty.")
        task["name"] = name
    if priority is not None:
        if priority not in PRIORITIES:
            raise ValueError("Priority must be: low, medium or high.")
        task["priority"] = priority
    if due is not None:
        task["due"] = due or None
        if task["due"] and task.get("every"):
            task["day_of_month"] = int(task["due"][8:10])
        elif not task["due"]:
            # with no date there's nothing to repeat from
            task["every"] = None
    if every is not None:
        if every:
            _repeat(task, every)
        else:
            task["every"] = None
    return task


def postpone(tasks, number, days=1, today=None):
    """Pushes the due date `days` ahead. A late task counts from today, not from the day it
    was due: pushing something two weeks late by one day would leave it late anyway."""
    task = get_task(tasks, number)
    if task["done"]:
        raise ValueError("Task is already done.")
    if days < 1:
        raise ValueError("Push it at least 1 day.")
    today = today or date.today()
    start = today
    if task.get("due"):
        start = max(today, datetime.strptime(task["due"], DUE_FORMAT).date())
    task["due"] = (start + timedelta(days=days)).strftime(DUE_FORMAT)
    return task


def skip(tasks, number, today=None):
    """Jumps a repeating task to its next date without marking it done, for the week there's
    no class or the month the bill doesn't come. A late one lands on the first date that
    hasn't passed yet, otherwise a daily task forgotten for a week would need seven skips."""
    task = get_task(tasks, number)
    if task["done"]:
        raise ValueError("Task is already done.")
    if not task.get("every"):
        raise ValueError(f"'{task['name']}' doesn't repeat, use later to push it or rm to drop it.")
    today = (today or date.today()).strftime(DUE_FORMAT)
    due = next_due(task["due"], task["every"], task.get("day_of_month"))
    while due < today:
        due = next_due(due, task["every"], task.get("day_of_month"))
    task["due"] = due
    return task


def move(tasks, number, to):
    """Puts the task at position `to`, the others slide to make room."""
    task = get_task(tasks, number)
    get_task(tasks, to)
    tasks.insert(to - 1, tasks.pop(number - 1))
    return task


def remove(tasks, number):
    get_task(tasks, number)  # validates the number
    return tasks.pop(number - 1)


def clear_done(tasks):
    """Removes the done tasks and returns how many were removed."""
    before = len(tasks)
    tasks[:] = [t for t in tasks if not t["done"]]
    return before - len(tasks)


def keep_removed(gone, path=None):
    """Saves what rm or clear just took out, with the positions they had, so undo can put it back.
    Only the last removal is kept."""
    with open((path or FILE) + ".removed", "w", encoding="utf-8") as f:
        json.dump([[n, t] for n, t in gone], f, ensure_ascii=False, indent=2)


def undo_removal(tasks, path=None):
    """Puts back what the last rm or clear removed, each one in the position it had
    (or at the end, when the list got shorter since). Returns the tasks restored."""
    saved = (path or FILE) + ".removed"
    if not os.path.exists(saved):
        raise ValueError("Nothing to undo, no task was removed since the last undo.")
    try:
        with open(saved, encoding="utf-8") as f:
            gone = [(int(n), _normalize(t)) for n, t in json.load(f)]
    except (ValueError, TypeError, OSError):
        os.remove(saved)
        raise ValueError("The removed tasks file couldn't be read, nothing to undo.")
    # in the order they were, so each one lands where it was before the ones after it
    for n, task in sorted(gone, key=lambda item: item[0]):
        tasks.insert(min(n, len(tasks) + 1) - 1, task)
    return [t for _, t in gone]


def forget_removed(path=None):
    saved = (path or FILE) + ".removed"
    if os.path.exists(saved):
        os.remove(saved)


def find(tasks, text):
    """Returns (number, task) for the tasks whose name has the text, ignoring case."""
    text = text.strip().lower()
    if not text:
        raise ValueError("Type something to search for.")
    return [(i, t) for i, t in enumerate(tasks, 1) if text in t["name"].lower()]


def pick(tasks, text):
    """The number shown by list, or a piece of the name when only one task has it."""
    if text.strip().isdigit():
        return int(text)
    found = find(tasks, text)
    if not found:
        raise ValueError(f"No task has '{text.strip()}' in the name.")
    if len(found) > 1:
        numbers = ", ".join(str(i) for i, _ in found)
        raise ValueError(f"'{text.strip()}' is in more than one task ({numbers}), use the number.")
    return found[0][0]


def is_late(task, today=None):
    today = today or date.today().strftime(DUE_FORMAT)
    # same format on both sides, so comparing the strings works
    return not task["done"] and bool(task["due"]) and task["due"] < today


def due_soon(tasks, today=None):
    """(late, due today) as (number, task) lists: what needs attention right now."""
    today = today or date.today().strftime(DUE_FORMAT)
    late = [(i, t) for i, t in enumerate(tasks, 1) if is_late(t, today)]
    now = [(i, t) for i, t in enumerate(tasks, 1) if not t["done"] and t["due"] == today]
    return late, now


def show_due_soon(tasks, indent=""):
    late, now = due_soon(tasks)
    if not late and not now:
        print(f"{indent}Nothing late and nothing due today.")
    for title, group in (("Late", late), ("Due today", now)):
        if group:
            print(f"{indent}{title}:")
            for i, task in group:
                when = f" (was due {task['due']})" if title == "Late" else ""
                print(f"{indent}  {i}. {task['name']}{when}")


def week_ahead(tasks, today=None, days=7):
    """Pending tasks due from today to `days` days ahead, as (date, [(number, task)])
    for each day that has something. Late ones stay out, today shows them already."""
    today = today or date.today()
    last = (today + timedelta(days=days - 1)).strftime(DUE_FORMAT)
    first = today.strftime(DUE_FORMAT)
    by_day = {}
    for i, task in enumerate(tasks, 1):
        if not task["done"] and task["due"] and first <= task["due"] <= last:
            by_day.setdefault(task["due"], []).append((i, task))
    return sorted(by_day.items())


def show_week(tasks, today=None):
    today = today or date.today()
    ahead = week_ahead(tasks, today)
    if not ahead:
        print("Nothing due in the next 7 days.")
    for due, group in ahead:
        print(f"{due_label(due, today)}:")
        for i, task in group:
            print(f"  {i}. {PRIORITY_ICONS[task['priority']]} {task['name']}")
    late = sum(1 for t in tasks if is_late(t, today.strftime(DUE_FORMAT)))
    if late:
        # they don't fit in any day of the week, but shouldn't be forgotten either
        print(f"(and {late} late, see: todo.py today)")


def next_up(tasks, today=None, tag=None):
    """The one pending task to do now, as (number, task, why), or None.
    Late first (the oldest due date wins), then due today, then the highest
    priority, and between those the closest due date and then the list order."""
    today = today or date.today().strftime(DUE_FORMAT)
    pending = filtered(tasks, pending_only=True, tag=tag)
    if not pending:
        return None

    def rank(item):
        i, task = item
        due = task["due"]
        urgency = 0 if is_late(task, today) else 1 if due == today else 2
        return (urgency, -PRIORITIES.index(task["priority"]), due is None, due or "", i)

    i, task = min(pending, key=rank)
    if is_late(task, today):
        why = f"late, was due {task['due']}"
    elif task["due"] == today:
        why = "due today"
    elif task["priority"] == "high":
        why = "high priority"
    elif task["due"]:
        why = f"due {due_label(task['due'], datetime.strptime(today, DUE_FORMAT).date())}"
    else:
        why = "first in the list"
    return i, task, why


def done_lately(tasks, days=7, now=None):
    """How many were finished in the last `days` days, counting today."""
    now = now or datetime.now()
    since = (now - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    # done_at is "YYYY-MM-DD HH:MM", so the first 10 characters are the day
    return sum(1 for t in tasks if t["done"] and t["done_at"] and t["done_at"][:10] >= since)


def streak(tasks, today=None):
    """Days in a row with at least one task done, up to today. A day that only started
    doesn't break it yet: with nothing done today, it counts up to yesterday."""
    today = today or date.today()
    days = {t["done_at"][:10] for t in tasks if t["done"] and t["done_at"]}
    day = today if today.strftime("%Y-%m-%d") in days else today - timedelta(days=1)
    count = 0
    while day.strftime("%Y-%m-%d") in days:
        count += 1
        day -= timedelta(days=1)
    return count


def done_by_day(tasks, days=7, today=None, tag=None):
    """What was finished in the last `days` days, counting today, as (label, [(number, task)])
    with the most recent day first and the tasks in the order they were finished."""
    if not 1 <= days <= 3650:
        raise ValueError("Days must be from 1 to 3650.")
    today = today or date.today()
    since = (today - timedelta(days=days - 1)).strftime(DUE_FORMAT)
    by_day = {}
    for i, task in filtered(tasks, done_only=True, tag=tag):
        # tasks finished in the first version have no date
        if task["done_at"] and task["done_at"][:10] >= since:
            by_day.setdefault(task["done_at"][:10], []).append((i, task))

    labels = {today.strftime(DUE_FORMAT): "today",
              (today - timedelta(days=1)).strftime(DUE_FORMAT): "yesterday"}
    for back in range(2, 7):
        day = today - timedelta(days=back)
        labels[day.strftime(DUE_FORMAT)] = f"{WEEKDAYS[day.weekday()]} ({day.strftime(DUE_FORMAT)})"
    return [(labels.get(day, day), sorted(group, key=lambda item: item[1]["done_at"]))
            for day, group in sorted(by_day.items(), reverse=True)]


def show_log(tasks, days=7, today=None, tag=None):
    log = done_by_day(tasks, days, today, tag)
    if not log:
        span = "today" if days == 1 else f"in the last {days} days"
        print(f"Nothing done {span}" + (f" with #{tag.lstrip('#')}." if tag else "."))
    for label, group in log:
        print(f"{label}:")
        for i, task in group:
            print(f"  {task['done_at'][11:]}  {task['name']}  [{i}]")


def due_label(due, today=None):
    """"today", "tomorrow", the weekday for this week, or the date: a date alone made
    you work out what day 2026-11-26 is."""
    today = today or date.today()
    days = (datetime.strptime(due, DUE_FORMAT).date() - today).days
    if days == 0:
        return "today"
    if days == 1:
        return "tomorrow"
    if 1 < days < 7:
        return f"{WEEKDAYS[(today.weekday() + days) % 7]} ({due})"
    return due


def summary(tasks):
    done = sum(1 for t in tasks if t["done"])
    late = sum(1 for t in tasks if is_late(t))
    return {"total": len(tasks), "done": done, "pending": len(tasks) - done, "late": late}



def tags_of(name):
    """The #words in a task name, without the # and in lower case: "Fix login #Work" has work."""
    return {tag.lower() for tag in re.findall(r"(?<![\w#])#([\w-]+)", name)}


def tag_counts(tasks):
    """[(tag, pending, done)], the tags with the most pending first."""
    counts = {}
    for task in tasks:
        for tag in tags_of(task["name"]):
            pending, done = counts.get(tag, (0, 0))
            counts[tag] = (pending, done + 1) if task["done"] else (pending + 1, done)
    return sorted(((tag, p, d) for tag, (p, d) in counts.items()), key=lambda c: (-c[1], c[0]))


CHECKBOX = re.compile(r"(?:[-*+]|\d+[.)])\s+\[([ xX])\]\s+(.*)")


def read_checklist(text):
    """[(name, done)] from a markdown checklist. Without any checkbox, every line is a task:
    bullets and numbers are dropped, headings and --- lines are skipped."""
    lines = [line.strip() for line in text.splitlines()]
    boxes = [found for found in map(CHECKBOX.fullmatch, lines) if found]
    if boxes:
        # the rest of the file is notes around the checklist
        return [(box[2].strip(), box[1] != " ") for box in boxes if box[2].strip()]
    items = []
    for line in lines:
        # "# Title" is a heading, "#work call Ana" is a task that starts with a tag
        if re.match(r"#+(\s|$)", line) or re.fullmatch(r"[-*_\s]*", line):
            continue
        items.append((re.sub(r"^([-*+]|\d+[.)])\s+", "", line), False))
    return items


def import_checklist(tasks, text):
    """Adds what's in the checklist and returns (added, how many were skipped).
    One that is still pending isn't added again, so the same file can be imported twice.
    One that is done on the list only comes back if it's unchecked in the file."""
    added, skipped = [], 0
    for name, done in read_checklist(text):
        if any(t["name"].casefold() == name.casefold() and (done or not t["done"]) for t in tasks):
            skipped += 1
            continue
        task = create_task(tasks, name)
        # no done_at: the file doesn't say when, and today would inflate stats and log
        task["done"] = done
        added.append(task)
    return added, skipped


def read_text(path):
    """The content of a file, or what was piped in when the path is "-"."""
    if path == "-":
        return sys.stdin.read()
    try:
        # utf-8-sig drops the BOM that Notepad can put at the start
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except UnicodeDecodeError:
        raise ValueError(f"{path} isn't a UTF-8 text file.") from None
    except OSError as error:
        raise ValueError(f"Couldn't read {path}: {error.strerror}.") from None


def filtered(tasks, pending_only=False, done_only=False, priority=None, late_only=False, tag=None):
    """Returns (number, task) for the tasks that pass the filters, numbers starting at 1."""
    tag = tag.lstrip("#").lower() if tag else None
    return [(i, t) for i, t in enumerate(tasks, 1)
            if not (pending_only and t["done"])
            and not (done_only and not t["done"])
            and not (late_only and not is_late(t))
            and (priority is None or t["priority"] == priority)
            and (tag is None or tag in tags_of(t["name"]))]


def list_tasks(tasks, pending_only=False, priority=None, by_priority=False, done_only=False,
               late_only=False, by_due=False, tag=None):
    visible = filtered(tasks, pending_only, done_only, priority, late_only, tag)
    if by_priority:
        # high first; the numbers stay the same so done/rm still work with them
        visible.sort(key=lambda item: -PRIORITIES.index(item[1]["priority"]))
    if by_due:
        # closest date first, the ones without a date at the end
        visible.sort(key=lambda item: (item[1]["due"] is None, item[1]["due"] or ""))
    if not visible:
        print("\n  No tasks to show.\n")
        return
    title = ("📋 Pending tasks:" if pending_only
             else "📋 Done tasks:" if done_only
             else "📋 Late tasks:" if late_only
             else "📋 Your tasks:")
    print(f"\n  {title}")
    print("  " + "-" * 45)
    for i, task in visible:
        status = "✅" if task["done"] else "⬜"
        icon = PRIORITY_ICONS.get(task["priority"], "")
        due = ""
        if task["due"] and not task["done"]:
            due = f"  (late, was due {task['due']})" if is_late(task) else f"  (due {due_label(task['due'])})"
        repeats = f"  ↻ every {task['every']}" if task.get("every") and not task["done"] else ""
        print(f"  {i}. {status} {icon} {task['name']}{due}{repeats}")
        if task["done_at"]:
            print(f"        done on {task['done_at']}")
    s = summary(tasks)
    late = f" · {s['late']} late" if s["late"] else ""
    print("  " + "-" * 45)
    print(f"  {s['done']}/{s['total']} done · {s['pending']} pending{late}\n")


def read_number(message):
    try:
        return int(input(message))
    except ValueError:
        return -1


def normalize_priority(text):
    """Accepts "Medium", "medium" or just the initial (l/m/h)."""
    clean = text.strip().lower()
    shortcuts = {p[0]: p for p in PRIORITIES}
    return shortcuts.get(clean, clean)


def read_priority(current=None):
    default = current or "medium"
    text = input(f"  Priority (low/medium/high) [{default}]: ")
    return normalize_priority(text) or default


def read_due(current=None):
    """Blank answer gives None: no date when adding, keep the old one when editing.
    A date it can't read asks again, so a typo doesn't save the task without one."""
    while True:
        text = input(f"  Due date (YYYY-MM-DD, today, fri, +3, none) [{current or 'none'}]: ").strip()
        if not text:
            return None
        try:
            return parse_due(text)
        except ValueError as error:
            print(f"  ⚠️  {error}")


def run(action, *args, **kwargs):
    """Runs the function and shows the error without breaking the program."""
    try:
        return action(*args, **kwargs)
    except (ValueError, IndexError) as error:
        print(f"  ⚠️  {error}\n")
        return None


def menu():
    print("\n  ================================")
    print("          📝 To-Do List          ")
    print("  ================================")
    print("  1. Show all tasks")
    print("  2. Show pending tasks")
    print("  3. Add task")
    print("  4. Complete task")
    print("  5. Reopen task")
    print("  6. Edit task")
    print("  7. Remove task")
    print("  8. Clear done tasks")
    print("  9. Search tasks")
    print("  10. Late and due today")
    print("  11. Move a task up or down")
    print("  0. Quit")
    print("  ================================")
    return input("  Choose an option: ").strip()


def run_option(option, tasks):
    """Runs a menu option. Returns False when it's time to quit."""
    if option == "1":
        list_tasks(tasks)
    elif option == "2":
        list_tasks(tasks, pending_only=True)
    elif option == "3":
        name = input("  Task name: ")
        priority = read_priority()
        task = run(create_task, tasks, name, priority, read_due())
        if task:
            save_tasks(tasks)
            print(f"  ✅ Task '{task['name']}' added!\n")
    elif option == "4":
        list_tasks(tasks, pending_only=True)
        task = run(complete, tasks, read_number("  Number of the task to complete: "))
        if task:
            save_tasks(tasks)
            print(f"  ✅ '{task['name']}' marked as done!\n")
    elif option == "5":
        list_tasks(tasks)
        task = run(reopen, tasks, read_number("  Number of the task to reopen: "))
        if task:
            save_tasks(tasks)
            print(f"  🔄 '{task['name']}' is pending again.\n")
    elif option == "6":
        list_tasks(tasks)
        number = read_number("  Number of the task to edit: ")
        current = run(get_task, tasks, number)
        if current:
            new_name = input(f"  New name [{current['name']}]: ").strip() or None
            priority = read_priority(current["priority"])
            task = run(edit, tasks, number, new_name, priority, read_due(current["due"]))
            if task:
                save_tasks(tasks)
                print("  ✏️  Task updated!\n")
    elif option == "7":
        list_tasks(tasks)
        number = read_number("  Number of the task to remove: ")
        removed = run(remove, tasks, number)
        if removed:
            save_tasks(tasks)
            keep_removed([(number, removed)])
            print(f"  🗑️  '{removed['name']}' removed!\n")
    elif option == "8":
        gone = [(i, t) for i, t in enumerate(tasks, 1) if t["done"]]
        count = clear_done(tasks)
        save_tasks(tasks)
        if gone:
            keep_removed(gone)
        print(f"  🧹 {count} done task(s) removed.\n")
    elif option == "9":
        found = run(find, tasks, input("  Search for: "))
        if found is None:
            return True
        for i, task in found:
            print(f"  {i}. {'✅' if task['done'] else '⬜'} {task['name']}")
        print(f"  {len(found)} task(s) found.\n")
    elif option == "10":
        print()
        show_due_soon(tasks, "  ")
        print()
    elif option == "11":
        list_tasks(tasks)
        number = read_number("  Number of the task to move: ")
        task = run(move, tasks, number, read_number("  New position: "))
        if task:
            save_tasks(tasks)
            print(f"  ↕️  '{task['name']}' moved.\n")
    elif option == "0":
        print("\n  See you! 👋\n")
        return False
    else:
        print("  ⚠️  Invalid option.\n")

    return True


def cli(argv, path=None):
    """Direct commands, for when you don't want the menu: python todo.py add "Buy bread" -p high"""
    parser = argparse.ArgumentParser(
        prog="todo.py",
        description="To-do list. Without a command it opens the menu.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("list", help="show the tasks")
    which = show.add_mutually_exclusive_group()
    which.add_argument("--pending", action="store_true", help="only the ones not done")
    which.add_argument("--done", action="store_true", help="only the ones already done")
    which.add_argument("--late", action="store_true", help="only the ones past their due date")
    show.add_argument("-p", "--priority", type=normalize_priority, choices=PRIORITIES,
                      help="only this priority")
    show.add_argument("-t", "--tag", help="only the tasks with this #tag in the name")
    show.add_argument("-s", "--sort", action="store_true", help="high priority first")
    show.add_argument("--by-due", action="store_true", help="closest due date first")
    show.add_argument("--json", action="store_true", help="print the raw tasks, to use in scripts")
    show.add_argument("--md", action="store_true", help="markdown checklist, to paste in an issue or notes")

    add = commands.add_parser("add", help="add a task")
    add.add_argument("name", nargs="+", help="task name (quotes are optional)")
    add.add_argument("-p", "--priority", default="medium", type=normalize_priority,
                     help="low, medium or high (or l/m/h)")
    add.add_argument("-d", "--due", type=due_arg, help="YYYY-MM-DD, today, tomorrow, a weekday, next week, +N days or +Nw weeks")
    add.add_argument("-e", "--every", type=every_arg, help="day, week or month: when it's done, the next one is added")

    bring = commands.add_parser("import", help="add the tasks from a markdown checklist or a plain list")
    bring.add_argument("file", help="text file with one task per line, or - to read what's piped in")

    finish = commands.add_parser("done", help="mark as done (numbers, or a piece of the name)")
    finish.add_argument("numbers", nargs="+")

    back = commands.add_parser("reopen", help="mark as pending again (numbers, or a piece of the name)")
    back.add_argument("numbers", nargs="+")

    delete = commands.add_parser("rm", help="remove (numbers, or a piece of the name)")
    delete.add_argument("numbers", nargs="+", help="the task numbers shown by list, or a piece of the name")

    commands.add_parser("clear", help="remove the done tasks")
    commands.add_parser("undo", help="bring back what the last rm or clear removed")

    change = commands.add_parser("edit", help="rename a task or change its priority or due date")
    change.add_argument("number", type=int)
    change.add_argument("-n", "--name")
    change.add_argument("-p", "--priority", type=normalize_priority)
    change.add_argument("-d", "--due", type=due_arg, help="new due date, or none to remove it")
    change.add_argument("-e", "--every", type=every_arg, help="day, week, month, or none to stop repeating")

    push = commands.add_parser("later", help="push the due date ahead (numbers, or a piece of the name)")
    push.add_argument("numbers", nargs="+")
    push.add_argument("-b", "--by", type=int, default=1, metavar="DAYS", help="how many days (default: 1)")

    jump = commands.add_parser("skip", help="move a repeating task to its next date without doing it")
    jump.add_argument("numbers", nargs="+", help="the task numbers shown by list, or a piece of the name")

    search = commands.add_parser("find", help="search tasks by name")
    search.add_argument("text", nargs="+")

    commands.add_parser("stats", help="how many are done and pending")
    commands.add_parser("tags", help="the #tags used in the names, with how many tasks each")
    commands.add_parser("today", help="what's late and what's due today")
    commands.add_parser("week", help="what's due in the next 7 days, day by day")
    log = commands.add_parser("log", help="what you finished lately, day by day")
    log.add_argument("-n", "--days", type=int, default=7, help="how many days back, counting today (default: 7)")
    log.add_argument("-t", "--tag", help="only the tasks with this #tag")
    upcoming = commands.add_parser("next", help="the one task to do now, and why")
    upcoming.add_argument("--tag", help="only among the tasks with this #tag")

    reorder = commands.add_parser("move", help="change a task's position in the list")
    reorder.add_argument("number", type=int)
    reorder.add_argument("to", type=int, help="the new position")

    args = parser.parse_args(argv)
    tasks = load_tasks(path)
    gone = None

    try:
        if args.command == "list" and (args.md or args.json):
            chosen = [t for _, t in filtered(tasks, args.pending, args.done, args.priority, args.late, args.tag)]
            if args.json:
                print(json.dumps(chosen, ensure_ascii=False, indent=2))
            else:
                for task in chosen:
                    print(f"- [{'x' if task['done'] else ' '}] {task['name']}")
            return 0
        if args.command == "list":
            list_tasks(tasks, pending_only=args.pending, priority=args.priority,
                       by_priority=args.sort, done_only=args.done, late_only=args.late,
                       by_due=args.by_due, tag=args.tag)
            return 0
        if args.command == "tags":
            counts = tag_counts(tasks)
            for tag, pending, done in counts:
                print(f"#{tag:<15} {pending} pending, {done} done")
            if not counts:
                print("No tags yet. Put a #word in a task name, like: add Fix the login #work")
            return 0
        if args.command == "find":
            found = find(tasks, " ".join(args.text))
            for i, task in found:
                print(f"{i}. {'[x]' if task['done'] else '[ ]'} {task['name']}")
            if not found:
                print("Nothing found.")
            return 0
        if args.command == "today":
            show_due_soon(tasks)
            return 0
        if args.command == "week":
            show_week(tasks)
            return 0
        if args.command == "log":
            show_log(tasks, args.days, tag=args.tag)
            return 0
        if args.command == "next":
            chosen = next_up(tasks, tag=args.tag)
            if chosen is None:
                print("Nothing pending" + (f" with #{args.tag.lstrip('#')}." if args.tag else ". Nice."))
                return 0
            i, task, why = chosen
            print(f"{i}. {PRIORITY_ICONS[task['priority']]} {task['name']}  ({why})")
            return 0
        if args.command == "stats":
            s = summary(tasks)
            pending = [t["priority"] for t in tasks if not t["done"]]
            parts = [f"{pending.count(p)} {p}" for p in reversed(PRIORITIES) if p in pending]
            detail = f" ({', '.join(parts)})" if parts else ""
            late = f", {s['late']} late" if s["late"] else ""
            print(f"{s['done']}/{s['total']} done, {s['pending']} pending{detail}{late}")
            week = done_lately(tasks)
            if week:
                print(f"{week} done in the last 7 days")
            run = streak(tasks)
            # one day isn't a streak yet
            if run > 1:
                print(f"{run} days in a row with something done")
            return 0
        if args.command == "add":
            name = " ".join(args.name).strip()
            # it still adds (two "Call mom" can be on purpose), but says so, since it's
            # usually the same task typed again
            twin = next((i for i, t in enumerate(tasks, 1)
                         if not t["done"] and t["name"].casefold() == name.casefold()), None)
            task = create_task(tasks, name, args.priority, args.due, args.every or None)
            message = f"Added: {task['name']}"
            if twin:
                message += f"\n(it was already on the list as {twin}, still pending)"
        elif args.command == "import":
            added, skipped = import_checklist(tasks, read_text(args.file))
            if not added and not skipped:
                raise ValueError("No tasks found in there.")
            lines = [f"Added: {t['name']}" + (" (already done)" if t["done"] else "") for t in added]
            if skipped:
                lines.append(f"({skipped} skipped, already on the list)")
            message = "\n".join(lines)
        elif args.command == "done":
            # if one number is wrong nothing gets saved, so it's all or nothing
            # numbers are read first: a repeating task adds its next one at the end of the list
            done = [complete(tasks, n) for n in [pick(tasks, n) for n in args.numbers]]
            message = "\n".join(f"Done: {t['name']}" + (f" (next one due {due_label(t['followed_by'])})" if t.get("followed_by") else "")
                                for t in done)
        elif args.command == "reopen":
            names = [reopen(tasks, pick(tasks, n))["name"] for n in args.numbers]
            message = "\n".join(f"Pending again: {name}" for name in names)
        elif args.command == "later":
            pushed = [postpone(tasks, pick(tasks, n), args.by) for n in args.numbers]
            message = "\n".join(f"Now due {due_label(t['due'])}: {t['name']}" for t in pushed)
        elif args.command == "skip":
            # a set, so "skip gym gym" doesn't jump two weeks
            numbers = sorted({pick(tasks, n) for n in args.numbers})
            skipped = [skip(tasks, n) for n in numbers]
            message = "\n".join(f"Skipped, next one due {due_label(t['due'])}: {t['name']}" for t in skipped)
        elif args.command == "move":
            message = f"Moved to {args.to}: {move(tasks, args.number, args.to)['name']}"
        elif args.command == "edit":
            if args.name is None and args.priority is None and args.due is None and args.every is None:
                raise ValueError("Nothing to change, use --name, --priority, --due or --every.")
            task = edit(tasks, args.number, args.name, args.priority, args.due, args.every)
            message = f"Updated: {task['name']}"
        elif args.command == "rm":
            # every name is turned into its number before anything goes away
            numbers = [pick(tasks, n) for n in args.numbers]
            for n in numbers:
                get_task(tasks, n)
            # from the biggest number down, so removing one doesn't shift the others
            gone = [(n, tasks[n - 1]) for n in sorted(set(numbers))]
            removed = [remove(tasks, n)["name"] for n in sorted(set(numbers), reverse=True)]
            message = "\n".join(f"Removed: {name}" for name in reversed(removed))
            message += "\n(undo brings it back)" if len(removed) == 1 else "\n(undo brings them back)"
        elif args.command == "undo":
            back = undo_removal(tasks, path)
            message = "\n".join(f"Back: {t['name']}" for t in back)
        else:
            gone = [(i, t) for i, t in enumerate(tasks, 1) if t["done"]]
            count = clear_done(tasks)
            if not count:
                print("Nothing to clear, no task is done.")
                return 0
            message = f"{count} done task(s) removed. (undo brings them back)"
    except (ValueError, IndexError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    save_tasks(tasks, path)
    # only after the list is saved, so a failed save doesn't leave an undo for nothing
    if gone:
        keep_removed(gone, path)
    elif args.command == "undo":
        forget_removed(path)
    print(message)
    return 0


def main():
    # On Windows, with input or output redirected, Python uses cp1252
    # and the output breaks on the emojis
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    if len(sys.argv) > 1:
        sys.exit(cli(sys.argv[1:]))

    tasks = load_tasks()
    keep_going = True
    while keep_going:
        # Ctrl+C or Ctrl+D on any prompt (not just the menu) quits the program
        # instead of showing the Python error
        try:
            keep_going = run_option(menu(), tasks)
        except (EOFError, KeyboardInterrupt):
            keep_going = run_option("0", tasks)


if __name__ == "__main__":
    main()
