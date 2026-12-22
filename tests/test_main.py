"""タイマーの予約・完了数の復元・通知回数の回帰テスト

実行: python -m unittest discover -s tests
音声・設定ファイル・ログは差し替え、作業フォルダも一時フォルダへ移して実行する。
"""
import copy
import csv
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_original_cwd = os.getcwd()
_import_dir = tempfile.TemporaryDirectory()


class FakeSoundManager:
    def __init__(self, config):
        self.starts = 0
        self.reminders = 0

    def play_start_sound(self):
        self.starts += 1

    def play_reminder_sound(self):
        self.reminders += 1


def setUpModule():
    global main, config
    # config は import 時に settings.json を作るため、先に一時フォルダへ移る
    os.chdir(_import_dir.name)
    with mock.patch.dict(
        sys.modules, {"sound_manager": types.SimpleNamespace(SoundManager=FakeSoundManager)}
    ):
        import config
        import main


def tearDownModule():
    os.chdir(_original_cwd)
    _import_dir.cleanup()


class FakeMaster:
    """after を仮想時刻（ミリ秒）で動かす Tk の代役"""

    def __init__(self):
        self.now = 0
        self.jobs = {}
        self.next_id = 0

    def title(self, _text):
        pass

    def after(self, delay, callback, *args):
        self.next_id += 1
        self.jobs[self.next_id] = (self.now + delay, callback, args)
        return self.next_id

    def after_cancel(self, job_id):
        self.jobs.pop(job_id, None)

    def advance(self, milliseconds):
        end = self.now + milliseconds
        while self.jobs:
            job_id = min(self.jobs, key=lambda key: (self.jobs[key][0], key))
            due, callback, args = self.jobs[job_id]
            if due > end:
                break
            del self.jobs[job_id]
            self.now = due
            callback(*args)
        self.now = end


class FakeWidget:
    def __init__(self):
        self.options = {}

    def config(self, **options):
        self.options.update(options)


class TimerTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        os.chdir(self.directory.name)
        self.config = copy.deepcopy(config.DEFAULT_CONFIG)
        for patcher in (
            mock.patch.object(main, "load_config", lambda: self.config),
            mock.patch.object(main, "save_config", lambda _config: True),
            mock.patch.object(main.PomodoroTimer, "setup_ui", self.fake_setup_ui),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        os.chdir(_import_dir.name)
        self.directory.cleanup()

    @staticmethod
    def fake_setup_ui(timer):
        timer.timer_label = FakeWidget()
        timer.pomodoro_label = FakeWidget()
        timer.start_button = FakeWidget()

    def launch(self, work=1, rest=1, reminders=1):
        self.config["timer"].update(work_time=work, break_time=rest, reminder_interval=reminders)
        return main.PomodoroTimer(FakeMaster())


class CountdownTest(TimerTestCase):
    def test_reset_and_restart_keeps_full_work_time(self):
        timer = self.launch()
        timer.toggle_timer()
        timer.master.advance(50_100)
        self.assertEqual(timer.timer_label.options["text"], "00:10")

        timer.reset_timer()
        timer.master.advance(100)
        timer.toggle_timer()
        self.assertEqual(len(timer.master.jobs), 1)

        timer.master.advance(59_900)
        self.assertEqual((timer.current_timer, timer.pomodoro_count), ("work", 0))
        self.assertEqual(timer.timer_label.options["text"], "00:01")
        timer.master.advance(100)
        self.assertEqual((timer.current_timer, timer.pomodoro_count), ("break", 1))

    def test_repeated_pause_and_resume_keeps_single_countdown(self):
        timer = self.launch()
        timer.toggle_timer()
        for _ in range(5):
            timer.master.advance(300)
            timer.toggle_timer()
            self.assertEqual(len(timer.master.jobs), 0)
            timer.toggle_timer()
            self.assertEqual(len(timer.master.jobs), 1)
        timer.master.advance(60_000)
        self.assertEqual((timer.current_timer, timer.pomodoro_count), ("break", 1))
        self.assertEqual(len(timer.master.jobs), 1)

    def test_stopping_at_last_second_does_not_complete(self):
        for stop in ("toggle_timer", "reset_timer"):
            with self.subTest(stop=stop):
                timer = self.launch()
                timer.toggle_timer()
                timer.master.advance(59_500)
                self.assertEqual(timer.timer_label.options["text"], "00:01")
                getattr(timer, stop)()
                timer.master.advance(5_000)
                self.assertEqual((timer.current_timer, timer.pomodoro_count), ("work", 0))

    def test_late_callback_of_old_countdown_is_ignored(self):
        timer = self.launch()
        timer.toggle_timer()
        _due, callback, args = next(iter(timer.master.jobs.values()))
        timer.reset_timer()
        timer.toggle_timer()
        callback(*args)
        self.assertEqual(len(timer.master.jobs), 1)
        self.assertEqual(timer.timer_label.options["text"], "01:00")

    def test_applying_settings_cancels_countdown(self):
        timer = self.launch()
        timer.toggle_timer()
        timer.apply_settings(self.config)
        self.assertEqual(len(timer.master.jobs), 0)
        self.assertFalse(timer.timer_running)


class CompletedCountTest(TimerTestCase):
    def restarted_count(self):
        return self.launch().pomodoro_count

    def test_unfinished_work_is_not_counted_after_restart(self):
        for _ in range(3):
            timer = self.launch()
            timer.toggle_timer()
            self.assertEqual(self.restarted_count(), 0)
            timer.master.advance(30_000)
            timer.toggle_timer()
            self.assertEqual(self.restarted_count(), 0)

    def test_completed_work_is_counted_once(self):
        timer = self.launch()
        timer.toggle_timer()
        timer.master.advance(60_000)
        self.assertEqual(timer.pomodoro_count, 1)
        for _ in range(3):
            self.assertEqual(self.restarted_count(), 1)
        timer.master.advance(60_000)
        self.assertEqual((timer.current_timer, self.restarted_count()), ("work", 1))

    def test_count_reset_to_zero_survives_restart(self):
        timer = self.launch()
        timer.toggle_timer()
        timer.master.advance(60_000)
        with mock.patch.object(main.tk, "messagebox", create=True) as messagebox:
            messagebox.askyesno.return_value = True
            timer.reset_pomodoro_count()
        self.assertEqual(self.restarted_count(), 0)

    def test_legacy_rows_are_read_by_meaning(self):
        # (状態, カウント) の並びと、期待する完了数
        cases = [
            ([("work", 1)], 0),
            ([("work", 1), ("work", 1)], 0),
            ([("work", 1), ("break", 1)], 1),
            ([("work", 1), ("break", 1), ("work", 2)], 1),
            # 休憩中のリセット後は休憩の通し番号が完了数より遅れる
            ([("work", 1), ("break", 1), ("", 1), ("work", 2), ("break", 1)], 2),
            ([("work", 3), ("", 0)], 0),
        ]
        now = datetime.now()
        for rows, expected in cases:
            with self.subTest(rows=rows):
                path = Path(f"log/pomodoro_log_{now:%Y-%m-%d}.csv")
                path.parent.mkdir(exist_ok=True)
                with path.open("w", newline="", encoding="shift_jis") as file:
                    writer = csv.writer(file)
                    writer.writerow(["タイムスタンプ", "開始時刻", "リセット時刻", "中断時刻", "状態", "カウント"])
                    for state, count in rows:
                        writer.writerow([f"{now:%Y-%m-%d %H:%M:%S}", "", "", "", state, count])
                timer = self.launch()
                self.assertEqual(timer.pomodoro_count, expected)
                # 旧形式のファイルへ続けて書いても完了数を維持する
                timer.toggle_timer()
                self.assertEqual(self.restarted_count(), expected)


class ReminderTest(TimerTestCase):
    def test_reminder_plays_exactly_the_configured_number_of_times(self):
        for work, reminders in ((25, 3), (25, 1), (1, 7), (1, 59)):
            with self.subTest(work=work, reminders=reminders):
                timer = self.launch(work=work, rest=5, reminders=reminders)
                timer.toggle_timer()
                timer.master.advance(work * 60_000)
                self.assertEqual(timer.current_timer, "break")
                self.assertEqual(timer.sound_manager.reminders, reminders)
                self.assertEqual(timer.sound_manager.starts, 2)
                timer.master.advance(299_000)
                self.assertEqual(timer.current_timer, "break")
                self.assertEqual(timer.sound_manager.reminders, reminders)

    def test_settings_reject_reminders_that_do_not_fit(self):
        import timer_settings

        def save(reminders):
            window = timer_settings.TimerSettingsWindow.__new__(timer_settings.TimerSettingsWindow)
            window.config = copy.deepcopy(config.DEFAULT_CONFIG)
            window.save_callback = mock.Mock()
            for name, value in (
                ("work_time", "1"), ("break_time", "5"), ("reminder_interval", reminders), ("volume", 50),
            ):
                setattr(window, name, mock.Mock(get=mock.Mock(return_value=value)))
            with mock.patch.object(timer_settings, "messagebox") as messagebox, \
                    self.assertNoLogs() if reminders == "59" else self.assertLogs():
                window.save_settings(close_window=False)
            return window.save_callback.called, messagebox.showerror.called

        self.assertEqual(save("59"), (True, False))
        self.assertEqual(save("60"), (False, True))


if __name__ == "__main__":
    unittest.main()
