# To-Do List

![Tests](https://github.com/ViniciuscLemos/todo-list/actions/workflows/tests.yml/badge.svg)

A to-do list for the terminal, written in Python. It was one of my first projects.

You can add tasks with a priority (low, medium or high) and a due date, mark them as done, reopen, edit, reorder, remove and clear the ones that are already done. Everything is saved to a `tasks.json` in the same folder as the script.

## How to use

```bash
git clone https://github.com/ViniciuscLemos/todo-list
cd todo-list
python todo.py
```

You don't need to install anything besides Python 3.

In the menu, option 10 shows what's late and what's due today. When asking for a due date it takes the same answers as `-d` (`friday`, `+3`...), also takes `+2w` for two weeks or `next week` for the coming Monday, keeps the current one if you just press Enter and asks again if it can't read what you typed.

There are also direct commands, for when you don't want to open the menu:

```bash
python todo.py add Study SQL for the exam -p high
python todo.py add Pay the rent -d 2026-11-05   # or -d today, tomorrow, friday, +3
python todo.py edit 2 -d none                   # removes the due date
python todo.py add Pay rent -d 2026-12-05 --every month   # when it's done, next month's is added (day and week too)
python todo.py later 2                          # one more day; -b 3 for three (a late one counts from today)
python todo.py skip rent                        # not this time: a repeating task goes to its next date without counting as done
python todo.py list --pending
python todo.py list --done
python todo.py list -p high   # only one priority
python todo.py list --sort    # high first, numbers don't change
python todo.py list --by-due  # closest due date first
python todo.py list --late    # only what's past its due date
python todo.py add Fix the login #work
python todo.py list --tag work   # only the tasks with #work in the name (also with --md and --json)
python todo.py tags           # every #tag, with how many are pending and done
python todo.py today          # what's late and what's due today, to run in the morning
python todo.py week           # the next 7 days, day by day, to plan on Sunday night
python todo.py next           # the one task to do now and why (late, due today, then high priority); --tag work too
python todo.py done 1 3       # done, reopen and rm take more than one number
python todo.py done bread     # or a piece of the name, when only one task has it (rm too)
python todo.py edit 1 -n "Study SQL and Python" -p m
python todo.py find sql
python todo.py stats          # also how many you finished in the last 7 days, and how many days in a row
python todo.py log            # what you finished in the last 7 days, day by day (-n 30 for a month, -t work for one tag)
python todo.py list --json   # raw tasks, for scripts
python todo.py list --md     # markdown checklist, to paste somewhere (--pending works here too)
python todo.py import notes.md   # adds the tasks from a checklist, or from a plain list with one per line
python todo.py move 3 1      # task 3 goes to the top
python todo.py rm 2
python todo.py clear          # removes the done ones
python todo.py undo           # brings back what the last rm or clear took out, in the same place
python todo.py --help
```

When something goes wrong (a task number that doesn't exist, for example) the command prints the error and exits with code 1, so it also works in scripts.

![Adding three tasks, finishing one and listing them with the direct commands](docs/screenshot-commands.png)

## What it looks like

![The task list in the terminal](docs/screenshot.png)

`log` is for when someone asks what you did this week. The number in brackets is the one to use with `reopen`. It reads the tasks still on the list, so the ones taken out by `clear` don't show up.

`skip` only works on tasks added with `--every`. A late one goes to the first date that hasn't passed, so a daily task forgotten for a week needs one `skip`, not seven. Taking the due date off a repeating task (`edit 2 -d none`) also stops it from repeating, since there's no date to count from.

`import` reads what `list --md` writes, so it also works to move a list to another computer (only the names and what's done, not dates or priorities). When the file has checkboxes, only those lines count and the notes around them are ignored. What's already on the list is skipped, so importing the same file again only adds what's new. Use `-` as the file to read from a pipe.

Tasks with a due date show it next to the name (as today, tomorrow or the weekday when it's this week), and once the day passes they show up as late (also counted in `stats`). Done tasks never count as late.

The dot is the priority (red is high, yellow medium, green low). When picking the priority you can type `medium`, `Medium` or just the initial (`h`, `m`, `l`).

If `tasks.json` is corrupted or in a weird format, the program keeps a copy of it as `tasks.json.corrupted` and starts a new list instead of crashing. It also writes to a temp file before swapping it with the real one, so if the computer shuts down halfway through, the old list is still intact.

## Tests

```bash
python -m unittest discover -s tests
```
