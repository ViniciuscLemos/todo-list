import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import todo  # noqa: E402

# the program does this in main(); the tests call the functions directly, and on a
# Windows console the warning with an emoji would break with cp1252
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class TestRules(unittest.TestCase):
    def setUp(self):
        self.tasks = []

    def test_create_task_fills_fields(self):
        task = todo.create_task(self.tasks, "  Study  ", "high")
        self.assertEqual(task["name"], "Study")
        self.assertEqual(task["priority"], "high")
        self.assertFalse(task["done"])
        self.assertIsNotNone(task["created_at"])
        self.assertEqual(len(self.tasks), 1)

    def test_create_task_rejects_empty_name(self):
        with self.assertRaises(ValueError):
            todo.create_task(self.tasks, "   ")

    def test_create_task_rejects_invalid_priority(self):
        with self.assertRaises(ValueError):
            todo.create_task(self.tasks, "x", "urgent")

    def test_find_rejects_blank_text(self):
        todo.create_task(self.tasks, "A")
        with self.assertRaises(ValueError):
            todo.find(self.tasks, "   ")

    def test_complete_and_reopen(self):
        todo.create_task(self.tasks, "A")
        todo.complete(self.tasks, 1)
        self.assertTrue(self.tasks[0]["done"])
        self.assertIsNotNone(self.tasks[0]["done_at"])
        with self.assertRaises(ValueError):
            todo.complete(self.tasks, 1)

        todo.reopen(self.tasks, 1)
        self.assertFalse(self.tasks[0]["done"])
        self.assertIsNone(self.tasks[0]["done_at"])

    def test_parse_due(self):
        today = todo.date.today()
        self.assertEqual(todo.parse_due("2026-02-03"), "2026-02-03")
        self.assertEqual(todo.parse_due(" Today "), today.isoformat())
        self.assertEqual(todo.parse_due("+7"), (today + todo.timedelta(days=7)).isoformat())
        self.assertEqual(todo.parse_due("none"), "")
        for wrong in ("2026-02-30", "03/02/2026", "+x", "fr", "+w", "+2x"):
            with self.assertRaises(ValueError):
                todo.parse_due(wrong)

    def test_due_in_weeks(self):
        today = todo.date.today()
        self.assertEqual(todo.parse_due("+2w"), (today + todo.timedelta(days=14)).isoformat())
        self.assertEqual(todo.parse_due("+2W"), todo.parse_due("+14"))
        # next week is the coming Monday, even when today is Sunday or Monday
        monday = todo.date.fromisoformat(todo.parse_due("Next week"))
        self.assertEqual(monday.weekday(), 0)
        self.assertTrue(1 <= (monday - today).days <= 7)

    def test_due_on_a_weekday(self):
        today = todo.date.today()
        for text in ("fri", "Friday"):
            due = todo.date.fromisoformat(todo.parse_due(text))
            self.assertEqual(due.weekday(), 4)
            # always ahead, within the next 7 days, never today
            self.assertTrue(1 <= (due - today).days <= 7)
        same_day = todo.WEEKDAYS[today.weekday()]
        self.assertEqual(todo.parse_due(same_day), (today + todo.timedelta(days=7)).isoformat())

    def test_invalid_number(self):
        todo.create_task(self.tasks, "A")
        for number in (0, 2, -1):
            with self.assertRaises(IndexError):
                todo.complete(self.tasks, number)

    def test_edit(self):
        todo.create_task(self.tasks, "A")
        todo.edit(self.tasks, 1, name="B", priority="low")
        self.assertEqual(self.tasks[0]["name"], "B")
        self.assertEqual(self.tasks[0]["priority"], "low")
        # None keeps the current value
        todo.edit(self.tasks, 1)
        self.assertEqual(self.tasks[0]["name"], "B")

    def test_remove(self):
        todo.create_task(self.tasks, "A")
        todo.create_task(self.tasks, "B")
        removed = todo.remove(self.tasks, 1)
        self.assertEqual(removed["name"], "A")
        self.assertEqual([t["name"] for t in self.tasks], ["B"])

    def test_clear_done(self):
        for name in "ABC":
            todo.create_task(self.tasks, name)
        todo.complete(self.tasks, 1)
        todo.complete(self.tasks, 3)
        self.assertEqual(todo.clear_done(self.tasks), 2)
        self.assertEqual([t["name"] for t in self.tasks], ["B"])

    def test_priority_accepts_any_case_and_initial(self):
        self.assertEqual(todo.normalize_priority("Medium"), "medium")
        self.assertEqual(todo.normalize_priority(" HIGH "), "high")
        self.assertEqual(todo.normalize_priority("l"), "low")
        self.assertEqual(todo.normalize_priority(""), "")
        self.assertEqual(todo.normalize_priority("urgent"), "urgent")  # create_task rejects it later

    def test_summary(self):
        todo.create_task(self.tasks, "A")
        todo.create_task(self.tasks, "B")
        todo.complete(self.tasks, 2)
        self.assertEqual(todo.summary(self.tasks), {"total": 2, "done": 1, "pending": 1, "late": 0})


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "tasks.json")

    def tearDown(self):
        self.folder.cleanup()

    def test_done_lately_counts_the_last_seven_days(self):
        from datetime import datetime
        now = datetime(2026, 11, 22, 10, 0)
        tasks = [{"done": True, "done_at": "2026-11-22 09:00"}, {"done": True, "done_at": "2026-11-16 23:59"},
                 {"done": True, "done_at": "2026-11-15 12:00"}, {"done": False, "done_at": None},
                 {"done": True, "done_at": None}]
        self.assertEqual(todo.done_lately(tasks, now=now), 2)

    def test_streak_counts_days_in_a_row(self):
        from datetime import date
        today = date(2026, 12, 11)
        done = lambda day: {"done": True, "done_at": f"{day} 10:00"}  # noqa: E731
        tasks = [done("2026-12-11"), done("2026-12-10"), done("2026-12-10"), done("2026-12-09"),
                 done("2026-12-07"), {"done": False, "done_at": None}]
        self.assertEqual(todo.streak(tasks, today), 3)
        # nothing done yet today: it still counts up to yesterday
        self.assertEqual(todo.streak(tasks[1:], today), 2)
        # a gap of a whole day ends it
        self.assertEqual(todo.streak([done("2026-12-09")], today), 0)
        self.assertEqual(todo.streak([], today), 0)

    def test_due_label_says_the_day(self):
        from datetime import date
        wednesday = date(2026, 11, 25)
        self.assertEqual(todo.due_label("2026-11-25", wednesday), "today")
        self.assertEqual(todo.due_label("2026-11-26", wednesday), "tomorrow")
        self.assertEqual(todo.due_label("2026-11-28", wednesday), "saturday (2026-11-28)")
        self.assertEqual(todo.due_label("2026-12-10", wednesday), "2026-12-10")

    def test_save_and_load(self):
        tasks = []
        todo.create_task(tasks, "Read", "high")
        todo.save_tasks(tasks, self.path)
        self.assertEqual(todo.load_tasks(self.path), tasks)

    def test_missing_file_returns_empty_list(self):
        self.assertEqual(todo.load_tasks(self.path), [])

    def test_old_format_gets_filled_in(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump([{"name": "Old one", "done": True}], f)
        task = todo.load_tasks(self.path)[0]
        self.assertEqual(task["priority"], "medium")
        self.assertIn("created_at", task)

    def test_corrupted_file_makes_backup(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{this is not json")
        self.assertEqual(todo.load_tasks(self.path), [])
        self.assertTrue(os.path.exists(self.path + ".corrupted"))

    def test_json_in_wrong_shape_also_makes_backup(self):
        for content in ('{"name": "not a list"}', '["loose text"]', '[{"no_name": true}]'):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            self.assertEqual(todo.load_tasks(self.path), [])
            self.assertTrue(os.path.exists(self.path + ".corrupted"))


class TestMenu(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.old_file = todo.FILE
        todo.FILE = os.path.join(self.folder.name, "tasks.json")
        self.tasks = []
        todo.create_task(self.tasks, "Pay rent", due="2030-01-10")

    def tearDown(self):
        todo.FILE = self.old_file
        self.folder.cleanup()

    def answer(self, option, *answers):
        replies = iter(answers)
        original = todo.input if hasattr(todo, "input") else None
        todo.input = lambda _prompt="": next(replies)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                todo.run_option(option, self.tasks)
        finally:
            if original is None:
                del todo.input
            else:
                todo.input = original
        return output.getvalue()

    def test_edit_keeps_the_due_date_when_left_blank(self):
        self.answer("6", "1", "", "", "")
        self.assertEqual(self.tasks[0]["due"], "2030-01-10")

    def test_edit_changes_or_clears_the_due_date(self):
        self.answer("6", "1", "", "", "2030-02-01")
        self.assertEqual(self.tasks[0]["due"], "2030-02-01")
        self.answer("6", "1", "", "", "none")
        self.assertIsNone(self.tasks[0]["due"])

    def test_a_due_date_it_cant_read_is_asked_again(self):
        output = self.answer("3", "Call the bank", "", "next year", "2030-03-01")
        self.assertIn("Due date must be", output)
        self.assertEqual(self.tasks[-1]["due"], "2030-03-01")

    def test_late_and_due_today_from_the_menu(self):
        todo.create_task(self.tasks, "Old bill", due="2001-01-01")
        output = self.answer("10")
        self.assertIn("Late:", output)
        self.assertIn("2. Old bill (was due 2001-01-01)", output)
        self.assertNotIn("Pay rent", output)

    def test_move_from_the_menu(self):
        todo.create_task(self.tasks, "Gym")
        todo.create_task(self.tasks, "Groceries")
        self.answer("11", "3", "1")
        self.assertEqual([t["name"] for t in self.tasks], ["Groceries", "Pay rent", "Gym"])
        self.assertIn("Invalid number", self.answer("11", "3", "9"))


class TestCli(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "tasks.json")

    def tearDown(self):
        self.folder.cleanup()

    def run_cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = todo.cli(list(args), self.path)
        return code, output.getvalue()

    def test_add_done_and_list(self):
        self.assertEqual(self.run_cli("add", "Buy", "bread", "-p", "h")[0], 0)
        self.run_cli("add", "Study SQL")
        self.assertEqual(self.run_cli("done", "1"), (0, "Done: Buy bread\n"))

        tasks = todo.load_tasks(self.path)
        self.assertEqual([t["priority"] for t in tasks], ["high", "medium"])
        self.assertTrue(tasks[0]["done"])

        code, text = self.run_cli("list", "--pending")
        self.assertIn("Study SQL", text)
        self.assertNotIn("Buy bread", text)

    def test_errors_return_1_and_dont_save(self):
        self.run_cli("add", "Only one")
        code, text = self.run_cli("rm", "5")
        self.assertEqual(code, 1)
        self.assertIn("Invalid number", text)
        self.assertEqual(len(todo.load_tasks(self.path)), 1)

    def test_clear(self):
        self.run_cli("add", "A")
        self.run_cli("add", "B")
        self.run_cli("done", "2")
        self.assertEqual(self.run_cli("clear"), (0, "1 done task(s) removed. (undo brings them back)\n"))
        self.assertEqual([t["name"] for t in todo.load_tasks(self.path)], ["A"])

    def test_list_by_priority(self):
        self.run_cli("add", "Urgent", "-p", "h")
        self.run_cli("add", "Whenever", "-p", "l")
        code, text = self.run_cli("list", "-p", "high")
        self.assertIn("Urgent", text)
        self.assertNotIn("Whenever", text)

    def test_edit(self):
        self.run_cli("add", "Buy bred")
        self.assertEqual(self.run_cli("edit", "1", "-n", "Buy bread", "-p", "h"), (0, "Updated: Buy bread\n"))
        self.assertEqual(todo.load_tasks(self.path)[0]["priority"], "high")
        self.assertEqual(self.run_cli("edit", "1")[0], 1)

    def test_list_sorted_keeps_numbers(self):
        self.run_cli("add", "Later", "-p", "l")
        self.run_cli("add", "Now", "-p", "h")
        code, text = self.run_cli("list", "--sort")
        self.assertLess(text.index("2. "), text.index("1. "))

    def test_done_by_a_piece_of_the_name(self):
        self.run_cli("add", "Buy bread")
        self.run_cli("add", "Pay rent")
        self.run_cli("add", "Pay the gym")
        self.assertEqual(self.run_cli("done", "BREAD"), (0, "Done: Buy bread\n"))
        code, output = self.run_cli("done", "pay")
        self.assertEqual(code, 1)
        self.assertIn("more than one task (2, 3)", output)
        self.assertEqual(self.run_cli("done", "gym")[0], 0)
        self.assertEqual(self.run_cli("reopen", "gym"), (0, "Pending again: Pay the gym\n"))
        self.assertIn("No task has 'milk'", self.run_cli("done", "milk")[1])

    def test_add_says_when_the_task_is_already_pending(self):
        self.run_cli("add", "Buy bread")
        self.assertEqual(self.run_cli("add", "buy", "BREAD"),
                         (0, "Added: buy BREAD\n(it was already on the list as 1, still pending)\n"))
        self.run_cli("done", "1", "2")
        self.assertEqual(self.run_cli("add", "Buy bread"), (0, "Added: Buy bread\n"))

    def test_done_several(self):
        for name in ("A", "B", "C"):
            self.run_cli("add", name)
        self.assertEqual(self.run_cli("done", "1", "3"), (0, "Done: A\nDone: C\n"))
        self.assertEqual(self.run_cli("done", "2", "9")[0], 1)
        self.assertFalse(todo.load_tasks(self.path)[1]["done"])

    def test_list_json(self):
        self.run_cli("add", "Café", "-p", "h")
        code, text = self.run_cli("list", "--json")
        data = json.loads(text)
        self.assertEqual((data[0]["name"], data[0]["priority"]), ("Café", "high"))

    def test_clear_with_nothing_done(self):
        self.run_cli("add", "A")
        self.assertEqual(self.run_cli("clear"), (0, "Nothing to clear, no task is done.\n"))

    def test_list_markdown(self):
        self.run_cli("add", "A")
        self.run_cli("add", "B")
        self.run_cli("done", "2")
        self.assertEqual(self.run_cli("list", "--md"), (0, "- [ ] A\n- [x] B\n"))

    def test_add_and_edit_due_date(self):
        self.run_cli("add", "Pay rent", "-d", "2026-11-05")
        self.assertEqual(todo.load_tasks(self.path)[0]["due"], "2026-11-05")
        self.run_cli("edit", "1", "-d", "none")
        self.assertIsNone(todo.load_tasks(self.path)[0]["due"])
        with self.assertRaises(SystemExit):
            self.run_cli("edit", "1", "-d", "someday")

    def test_late_tasks_in_list_and_stats(self):
        self.run_cli("add", "Old bill", "-d", "2020-01-01")
        self.run_cli("add", "Later", "-d", "+30")
        self.run_cli("add", "Paid", "-d", "2020-01-01")
        self.run_cli("done", "3")
        code, text = self.run_cli("list")
        self.assertIn("Old bill  (late, was due 2020-01-01)", text)
        self.assertIn("Later  (due ", text)
        self.assertEqual(text.count("late"), 2)  # the done one isn't late
        self.assertEqual(self.run_cli("stats")[1], "1/3 done, 2 pending (2 medium), 1 late\n1 done in the last 7 days\n")

    def test_later_pushes_the_due_date(self):
        today = todo.date.today()
        ahead = (today + todo.timedelta(days=10)).strftime(todo.DUE_FORMAT)
        self.run_cli("add", "Old bill", "-d", "2020-01-01")
        self.run_cli("add", "Report", "-d", ahead)
        self.run_cli("add", "No date")
        code, text = self.run_cli("later", "bill", "2", "3", "-b", "2")
        self.assertEqual(code, 0)
        self.assertIn("Old bill", text)
        dues = [t["due"] for t in todo.load_tasks(self.path)]
        # the late one counts from today, the others from their own date (or today)
        self.assertEqual(dues, [(today + todo.timedelta(days=2)).strftime(todo.DUE_FORMAT),
                                (today + todo.timedelta(days=12)).strftime(todo.DUE_FORMAT),
                                (today + todo.timedelta(days=2)).strftime(todo.DUE_FORMAT)])
        self.run_cli("done", "1")
        self.assertEqual(self.run_cli("later", "1")[0], 1)
        self.assertEqual(self.run_cli("later", "2", "-b", "0")[0], 1)

    def test_a_repeating_task_comes_back_when_done(self):
        self.run_cli("add", "Pay rent", "-d", "2027-01-31", "--every", "month")
        code, text = self.run_cli("done", "rent")
        self.assertEqual(code, 0)
        self.assertIn("next one due", text)
        tasks = todo.load_tasks(self.path)
        self.assertEqual([(t["done"], t["due"]) for t in tasks], [(True, "2027-01-31"), (False, "2027-02-28")])
        # back on the 31st after the short month
        self.run_cli("done", "2")
        self.assertEqual(todo.load_tasks(self.path)[2]["due"], "2027-03-31")
        self.assertIn("↻ every month", self.run_cli("list", "--pending")[1])
        # it can stop repeating
        self.run_cli("edit", "3", "--every", "none")
        self.run_cli("done", "3")
        self.assertEqual(len(todo.load_tasks(self.path)), 3)
        with self.assertRaises(SystemExit):
            self.run_cli("add", "x", "--every", "year")

    def test_next_due(self):
        self.assertEqual(todo.next_due("2026-12-31", "day"), "2027-01-01")
        self.assertEqual(todo.next_due("2026-12-30", "week"), "2027-01-06")
        self.assertEqual(todo.next_due("2026-12-15", "month"), "2027-01-15")
        self.assertEqual(todo.next_due("2028-01-31", "month"), "2028-02-29")

    def test_tags(self):
        self.run_cli("add", "Fix the login #work", "-p", "h")
        self.run_cli("add", "Call the bank #home #Work")
        self.run_cli("add", "Buy bread #home")
        self.run_cli("add", "Learn C#")
        self.run_cli("done", "bread")
        code, text = self.run_cli("list", "--tag", "#WORK")
        self.assertEqual(code, 0)
        self.assertIn("Fix the login", text)
        self.assertIn("Call the bank", text)
        self.assertNotIn("bread", text)
        code, text = self.run_cli("list", "-t", "home", "--md", "--pending")
        self.assertEqual(text.strip(), "- [ ] Call the bank #home #Work")
        # "C#" isn't a tag, and the ones with the most pending come first
        self.assertEqual(todo.tag_counts(todo.load_tasks(self.path)), [("work", 2, 0), ("home", 1, 1)])
        code, text = self.run_cli("tags")
        self.assertIn("#work            2 pending, 0 done", text)
        os.remove(self.path)
        self.assertIn("No tags yet", self.run_cli("tags")[1])

    def test_list_late(self):
        self.run_cli("add", "Old bill", "-d", "2020-01-01")
        self.run_cli("add", "Later", "-d", "+30")
        self.run_cli("add", "No date")
        code, text = self.run_cli("list", "--late")
        self.assertIn("Late tasks", text)
        self.assertIn("Old bill", text)
        self.assertNotIn("Later", text)
        self.assertNotIn("No date", text)
        self.assertEqual(self.run_cli("list", "--late", "--md"), (0, "- [ ] Old bill\n"))

    def test_today(self):
        self.assertEqual(self.run_cli("today"), (0, "Nothing late and nothing due today.\n"))
        self.run_cli("add", "Old bill", "-d", "2020-01-01")
        self.run_cli("add", "Gym", "-d", "today")
        self.run_cli("add", "Later", "-d", "+3")
        self.run_cli("add", "Done today", "-d", "today")
        self.run_cli("done", "4")
        code, text = self.run_cli("today")
        self.assertEqual(text, "Late:\n  1. Old bill (was due 2020-01-01)\nDue today:\n  2. Gym\n")

    def test_week_groups_the_next_seven_days(self):
        tasks = []
        todo.create_task(tasks, "Rent", "high", "2026-12-18")
        todo.create_task(tasks, "Gym", "low", "2026-12-14")
        todo.create_task(tasks, "Dentist", "medium", "2026-12-18")
        todo.create_task(tasks, "Too far", "medium", "2026-12-21")
        todo.create_task(tasks, "Old bill", "medium", "2026-12-01")
        todo.create_task(tasks, "Already done", "medium", "2026-12-15")
        tasks[-1]["done"] = True
        ahead = todo.week_ahead(tasks, todo.date(2026, 12, 14))
        self.assertEqual([(due, [i for i, _ in group]) for due, group in ahead],
                         [("2026-12-14", [2]), ("2026-12-18", [1, 3])])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            todo.show_week(tasks, todo.date(2026, 12, 14))
        self.assertEqual(output.getvalue(),
                         "today:\n  2. 🟢 Gym\n"
                         "friday (2026-12-18):\n  1. 🔴 Rent\n  3. 🟡 Dentist\n"
                         "(and 1 late, see: todo.py today)\n")

    def test_next_picks_late_then_today_then_priority(self):
        tasks = []
        todo.create_task(tasks, "Read a book", "low")
        todo.create_task(tasks, "Fix the login #work", "high")
        todo.create_task(tasks, "Gym", "low", "2026-12-20")
        todo.create_task(tasks, "Old bill", "low", "2026-12-10")
        todo.create_task(tasks, "Older bill", "low", "2026-12-01")
        tasks[4]["done"] = True
        self.assertEqual(todo.next_up(tasks, "2026-12-20")[::2], (4, "late, was due 2026-12-10"))
        tasks[3]["done"] = True
        self.assertEqual(todo.next_up(tasks, "2026-12-20")[::2], (3, "due today"))
        tasks[2]["done"] = True
        self.assertEqual(todo.next_up(tasks, "2026-12-20")[::2], (2, "high priority"))
        self.assertEqual(todo.next_up(tasks, "2026-12-20", tag="#work")[0], 2)
        tasks[1]["done"] = True
        self.assertEqual(todo.next_up(tasks, "2026-12-20")[::2], (1, "first in the list"))
        tasks[0]["done"] = True
        self.assertIsNone(todo.next_up(tasks, "2026-12-20"))

    def test_next_prefers_the_closest_date_on_the_same_priority(self):
        tasks = []
        todo.create_task(tasks, "No date", "medium")
        todo.create_task(tasks, "Later", "medium", "2026-12-30")
        todo.create_task(tasks, "Sooner", "medium", "2026-12-22")
        self.assertEqual(todo.next_up(tasks, "2026-12-20")[::2], (3, "due tuesday (2026-12-22)"))

    def test_next_command(self):
        self.assertEqual(self.run_cli("next"), (0, "Nothing pending. Nice.\n"))
        self.run_cli("add", "Study", "-p", "h")
        self.run_cli("add", "Groceries #home")
        self.assertEqual(self.run_cli("next"), (0, "1. 🔴 Study  (high priority)\n"))
        self.assertEqual(self.run_cli("next", "--tag", "home"), (0, "2. 🟡 Groceries #home  (first in the list)\n"))
        self.assertEqual(self.run_cli("next", "--tag", "gym"), (0, "Nothing pending with #gym.\n"))

    def test_week_with_nothing_due(self):
        self.run_cli("add", "No date")
        self.run_cli("add", "Far away", "-d", "+30")
        self.assertEqual(self.run_cli("week"), (0, "Nothing due in the next 7 days.\n"))
        self.run_cli("add", "Soon", "-d", "tomorrow")
        code, text = self.run_cli("week")
        self.assertEqual((code, text), (0, "tomorrow:\n  3. 🟡 Soon\n"))

    def test_list_by_due_date(self):
        self.run_cli("add", "No date")
        self.run_cli("add", "Later", "-d", "2030-05-01")
        self.run_cli("add", "Sooner", "-d", "2030-01-10")
        code, text = self.run_cli("list", "--by-due")
        self.assertLess(text.index("Sooner"), text.index("Later"))
        self.assertLess(text.index("Later"), text.index("No date"))
        self.assertIn("3. ", text)  # the numbers stay the ones from the list

    def test_md_and_json_follow_the_filters(self):
        self.run_cli("add", "A", "-p", "h")
        self.run_cli("add", "B")
        self.run_cli("done", "2")
        self.assertEqual(self.run_cli("list", "--md", "--pending"), (0, "- [ ] A\n"))
        self.assertEqual(self.run_cli("list", "--md", "--done"), (0, "- [x] B\n"))
        code, text = self.run_cli("list", "--json", "-p", "high")
        self.assertEqual([t["name"] for t in json.loads(text)], ["A"])

    def test_move(self):
        for name in ("A", "B", "C"):
            self.run_cli("add", name)
        self.assertEqual(self.run_cli("move", "3", "1"), (0, "Moved to 1: C\n"))
        self.assertEqual([t["name"] for t in todo.load_tasks(self.path)], ["C", "A", "B"])
        self.assertEqual(self.run_cli("move", "1", "9")[0], 1)

    def test_list_done(self):
        self.run_cli("add", "Finished")
        self.run_cli("add", "Not yet")
        self.run_cli("done", "1")
        code, text = self.run_cli("list", "--done")
        self.assertIn("Done tasks", text)
        self.assertIn("Finished", text)
        self.assertNotIn("Not yet", text)

    def test_rm_several(self):
        for name in ("A", "B", "C", "D"):
            self.run_cli("add", name)
        self.assertEqual(self.run_cli("rm", "1", "3"), (0, "Removed: A\nRemoved: C\n(undo brings them back)\n"))
        self.assertEqual([t["name"] for t in todo.load_tasks(self.path)], ["B", "D"])

    def test_rm_by_name(self):
        for name in ("Buy bread", "Call the bank", "Pay rent"):
            self.run_cli("add", name)
        self.assertEqual(self.run_cli("rm", "bank", "3"), (0, "Removed: Call the bank\nRemoved: Pay rent\n(undo brings them back)\n"))
        self.assertEqual([t["name"] for t in todo.load_tasks(self.path)], ["Buy bread"])
        # a name nobody has removes nothing, not even the number next to it
        code, _ = self.run_cli("rm", "1", "dentist")
        self.assertEqual(code, 1)
        self.assertEqual(len(todo.load_tasks(self.path)), 1)

    def test_undo_puts_removed_tasks_back_where_they_were(self):
        for name in ("A", "B", "C", "D"):
            self.run_cli("add", name)
        self.run_cli("done", "B")
        self.run_cli("rm", "1", "4")
        self.assertEqual(self.run_cli("undo"), (0, "Back: A\nBack: D\n"))
        tasks = todo.load_tasks(self.path)
        self.assertEqual([t["name"] for t in tasks], ["A", "B", "C", "D"])
        self.assertTrue(tasks[1]["done"])
        # only once: the second undo has nothing left
        code, text = self.run_cli("undo")
        self.assertEqual(code, 1)
        self.assertIn("Nothing to undo", text)

    def test_undo_after_clear_and_only_the_last_removal(self):
        for name in ("A", "B", "C"):
            self.run_cli("add", name)
        self.run_cli("done", "1", "3")
        self.run_cli("rm", "2")
        self.run_cli("clear")
        self.assertEqual(self.run_cli("undo"), (0, "Back: A\nBack: C\n"))
        self.assertEqual([t["name"] for t in todo.load_tasks(self.path)], ["A", "C"])

    def test_undo_after_adding_more_tasks(self):
        for name in ("A", "B", "C"):
            self.run_cli("add", name)
        self.run_cli("rm", "3")
        self.run_cli("done", "1")
        self.run_cli("clear")
        self.run_cli("add", "E")
        # the clear is what gets undone (not the rm before it); A goes back to the top, E stays
        self.run_cli("undo")
        self.assertEqual([t["name"] for t in todo.load_tasks(self.path)], ["A", "B", "E"])

    def test_failed_rm_keeps_the_previous_undo(self):
        for name in ("A", "B"):
            self.run_cli("add", name)
        self.run_cli("rm", "1")
        self.assertEqual(self.run_cli("rm", "9")[0], 1)
        self.assertEqual(self.run_cli("undo"), (0, "Back: A\n"))

    def test_broken_undo_file(self):
        self.run_cli("add", "A")
        with open(self.path + ".removed", "w", encoding="utf-8") as f:
            f.write("{not json")
        code, text = self.run_cli("undo")
        self.assertEqual(code, 1)
        self.assertIn("couldn't be read", text)
        self.assertFalse(os.path.exists(self.path + ".removed"))
        self.assertEqual(len(todo.load_tasks(self.path)), 1)

    def test_reopen_several(self):
        for name in ("A", "B"):
            self.run_cli("add", name)
        self.run_cli("done", "1", "2")
        self.assertEqual(self.run_cli("reopen", "2", "1"), (0, "Pending again: B\nPending again: A\n"))

    def test_stats(self):
        self.assertEqual(self.run_cli("stats"), (0, "0/0 done, 0 pending\n"))
        self.run_cli("add", "A")
        self.run_cli("add", "B")
        self.run_cli("done", "1")
        self.assertEqual(self.run_cli("stats"), (0, "1/2 done, 1 pending (1 medium)\n1 done in the last 7 days\n"))

    def test_log_groups_by_day_newest_first(self):
        def done(name, at):
            return {"name": name, "done": True, "priority": "medium", "due": None, "done_at": at}
        tasks = [
            done("Report #work", "2026-12-24 15:10"),
            done("Bread", "2026-12-24 09:05"),
            done("Old", "2026-12-17 10:00"),
            done("Login #work", "2026-12-23 18:00"),
            done("Gym", "2026-12-18 07:30"),
            done("No date", None),
            {"name": "Pending", "done": False, "priority": "low", "due": None, "done_at": None},
        ]
        today = todo.date(2026, 12, 24)
        log = [(day, [(i, t["name"]) for i, t in group]) for day, group in todo.done_by_day(tasks, today=today)]
        # the 17th is the eighth day counting today, so it's out
        self.assertEqual(log, [("today", [(2, "Bread"), (1, "Report #work")]),
                               ("yesterday", [(4, "Login #work")]),
                               ("friday (2026-12-18)", [(5, "Gym")])])
        self.assertEqual(todo.done_by_day(tasks, days=8, today=today)[-1][0], "2026-12-17")
        self.assertEqual([day for day, _ in todo.done_by_day(tasks, today=today, tag="#Work")],
                         ["today", "yesterday"])

    def test_log_command(self):
        self.assertEqual(self.run_cli("log"), (0, "Nothing done in the last 7 days.\n"))
        self.run_cli("add", "Buy bread")
        self.run_cli("add", "Study SQL")
        self.run_cli("done", "2")
        code, text = self.run_cli("log", "-n", "1")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"^today:\n  \d\d:\d\d  Study SQL  \[2\]\n$")
        self.assertEqual(self.run_cli("log", "-n", "1", "-t", "home"), (0, "Nothing done today with #home.\n"))
        self.assertEqual(self.run_cli("log", "-n", "0")[0], 1)

    def test_checklist_with_notes_around_it(self):
        text = "# Trip\n\nThings to do:\n- [ ] Book hotel #trip\n  * [x] Passport\n1. [X] Visa\n- [ ]   \n- just a note\n"
        self.assertEqual(todo.read_checklist(text),
                         [("Book hotel #trip", False), ("Passport", True), ("Visa", True)])

    def test_skip_goes_to_the_next_date_without_doing_it(self):
        tasks, today = [], todo.date(2027, 1, 2)
        rent = todo.create_task(tasks, "Rent", due="2027-01-31", every="month")
        gym = todo.create_task(tasks, "Gym", due="2026-12-28", every="week")
        water = todo.create_task(tasks, "Water plants", due="2026-12-20", every="day")
        for n in (1, 2, 3):
            todo.skip(tasks, n, today)
        # the late ones land on the first date still ahead, today included
        self.assertEqual([rent["due"], gym["due"], water["due"]], ["2027-02-28", "2027-01-04", "2027-01-02"])
        self.assertFalse(rent["done"] or rent["done_at"])
        # the 31st comes back after the short month
        self.assertEqual(todo.skip(tasks, 1, today)["due"], "2027-03-31")
        self.assertEqual(len(tasks), 3)

    def test_skip_command(self):
        tomorrow = todo.date.today() + todo.timedelta(days=1)
        self.run_cli("add", "Gym", "-d", tomorrow.strftime(todo.DUE_FORMAT), "--every", "week")
        self.run_cli("add", "Call mom")
        after = (tomorrow + todo.timedelta(weeks=1)).strftime(todo.DUE_FORMAT)
        # the same task named twice is skipped once
        self.assertEqual(self.run_cli("skip", "gym", "1"), (0, f"Skipped, next one due {after}: Gym\n"))
        code, text = self.run_cli("skip", "gym", "mom")
        self.assertEqual(code, 1)
        self.assertIn("'Call mom' doesn't repeat", text)
        # one of them was wrong, so the other stays where it was
        self.assertEqual(todo.load_tasks(self.path)[0]["due"], after)
        # no date, nothing to repeat from
        self.run_cli("edit", "1", "-d", "none")
        self.assertIsNone(todo.load_tasks(self.path)[0]["every"])
        self.assertEqual(self.run_cli("skip", "1")[0], 1)

    def test_plain_list_takes_every_line(self):
        text = "# Groceries\r\n\r\n- Milk\r\n* Eggs\r\n2) Rice\r\n---\r\nBread\r\n#home fix the sink\r\n3 lemons\r\n"
        self.assertEqual([name for name, _ in todo.read_checklist(text)],
                         ["Milk", "Eggs", "Rice", "Bread", "#home fix the sink", "3 lemons"])

    def import_file(self, content):
        path = self.path + ".md"
        with open(path, "wb") as f:
            f.write(content)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return self.run_cli("import", path)

    def test_import_skips_what_is_already_there(self):
        self.run_cli("add", "Buy bread")
        self.run_cli("add", "Water the plants")
        self.run_cli("done", "2")
        # bread is still pending; the plants were done but the file has them to do again
        content = "\ufeff- [ ] buy bread\n- [ ] Water the plants\n- [x] Pay rent\n".encode("utf-8")
        self.assertEqual(self.import_file(content),
                         (0, "Added: Water the plants\nAdded: Pay rent (already done)\n(1 skipped, already on the list)\n"))
        tasks = todo.load_tasks(self.path)
        self.assertEqual([t["done"] for t in tasks], [False, True, False, True])
        self.assertIsNone(tasks[3]["done_at"])
        self.assertEqual(self.import_file(content), (0, "(3 skipped, already on the list)\n"))
        self.assertEqual(len(todo.load_tasks(self.path)), 4)

    def test_import_reads_back_what_list_md_writes(self):
        self.run_cli("add", "Café #home")
        self.run_cli("add", "Study")
        self.run_cli("done", "2")
        _, exported = self.run_cli("list", "--md")
        os.remove(self.path)
        self.assertEqual(self.import_file(exported.encode("utf-8"))[0], 0)
        self.assertEqual(self.run_cli("list", "--md"), (0, exported))

    def test_import_errors(self):
        for content, message in ((b"# Only a title\n", "No tasks found"), (b"\xff\xfeM\x00", "isn't a UTF-8")):
            code, text = self.import_file(content)
            self.assertEqual(code, 1)
            self.assertIn(message, text)
        code, text = self.run_cli("import", self.path + ".nothing")
        self.assertEqual(code, 1)
        self.assertIn("Couldn't read", text)

    def test_find(self):
        self.run_cli("add", "Buy bread")
        self.run_cli("add", "Study SQL")
        self.run_cli("add", "buy milk")
        self.assertEqual(self.run_cli("find", "BUY"), (0, "1. [ ] Buy bread\n3. [ ] buy milk\n"))
        self.assertEqual(self.run_cli("find", "python"), (0, "Nothing found.\n"))


if __name__ == "__main__":
    unittest.main()
