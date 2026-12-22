import tkinter as tk
from tkinter import ttk, messagebox
import csv
from datetime import datetime
import os
import logging
from pathlib import Path

from config import load_config, save_config
from sound_manager import SoundManager
from timer_settings import TimerSettingsWindow

# ロギングの設定
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class PomodoroTimer:
    def __init__(self, master):
        self.master = master
        master.title("Pomodoro Timer")
        
        # 設定を読み込み
        self.config = load_config()
        
        # サウンドマネージャーを初期化
        self.sound_manager = SoundManager(self.config)
        
        # タイマーの状態を初期化
        self.timer_running = False
        self.work_seconds = self.config["timer"]["work_time"] * 60
        self.break_seconds = self.config["timer"]["break_time"] * 60
        self.current_timer = "work"
        
        # カウントダウンの予約（常に最大1本）
        self._countdown_after_id = None
        self._countdown_generation = 0
        
        # ログディレクトリを作成
        Path("log").mkdir(exist_ok=True)
        
        # CSVファイルの設定
        self.start_date = datetime.now().strftime("%Y-%m-%d")
        self.csv_file = f"log/pomodoro_log_{self.start_date}.csv"
        self.ensure_csv_file()
        
        # ポモドーロカウントを初期化
        self.pomodoro_count = self.get_today_pomodoro_count()
        self.work_count = self.pomodoro_count + 1
        self.break_count = self.pomodoro_count + 1
        
        self.setup_ui()
        
    def setup_ui(self):
        """UIの初期化"""
        # タイマーのラベル
        self.timer_label = ttk.Label(
            self.master,
            text=f"{self.config['timer']['work_time']:02d}:00",
            font=("Arial", 24)
        )
        self.timer_label.pack(pady=10)
        
        # ポモドーロカウントフレーム
        count_frame = ttk.Frame(self.master)
        count_frame.pack(pady=5)
        
        # ポモドーロカウントのラベル
        self.pomodoro_label = ttk.Label(
            count_frame,
            text=f"{self.pomodoro_count}ﾎﾟﾓﾄﾞｰﾛ終了",
            font=("Arial", 14)
        )
        self.pomodoro_label.pack(side=tk.LEFT, padx=5)
        
        # カウント編集ボタン
        ttk.Button(
            count_frame,
            text="編集",
            command=self.edit_pomodoro_count,
            width=6
        ).pack(side=tk.LEFT)
        
        # カウントリセットボタン
        ttk.Button(
            count_frame,
            text="リセット",
            command=self.reset_pomodoro_count,
            width=6
        ).pack(side=tk.LEFT, padx=5)
        
        # メインボタンフレーム
        button_frame = ttk.Frame(self.master)
        button_frame.pack(pady=5)
        
        # 開始/停止ボタン
        self.start_button = ttk.Button(
            button_frame,
            text="開始",
            command=self.toggle_timer
        )
        self.start_button.pack(side=tk.LEFT, padx=10)
        
        # リセットボタン
        self.reset_button = ttk.Button(
            button_frame,
            text="リセット",
            command=self.reset_timer
        )
        self.reset_button.pack(side=tk.LEFT)
        
        # 設定フレーム
        settings_frame = ttk.Frame(self.master)
        settings_frame.pack(pady=5)
        
        # 最前面表示ボタン
        self.is_topmost = self.config["window"].get("topmost", True)
        self.topmost_button = ttk.Button(
            settings_frame,
            text="最前面：オン" if self.is_topmost else "最前面：オフ",
            command=self.toggle_topmost
        )
        self.topmost_button.pack(side=tk.LEFT, padx=5)
        
        # 音声モード切り替えボタン
        self.sound_mode_button = ttk.Button(
            settings_frame,
            text="音声：ビープ音" if self.config["sound"]["use_beep"] else "音声：WAV",
            command=self.toggle_sound_mode
        )
        self.sound_mode_button.pack(side=tk.LEFT, padx=5)
        
        # 設定ボタン
        self.settings_button = ttk.Button(
            settings_frame,
            text="設定",
            command=self.show_settings
        )
        self.settings_button.pack(side=tk.LEFT)
        
        # 音量スライダー
        volume_frame = ttk.LabelFrame(self.master, text="音量", padding="5")
        volume_frame.pack(fill=tk.X, padx=10, pady=5)
        
        self.volume = tk.IntVar(value=self.config["sound"]["volume"])
        volume_scale = ttk.Scale(
            volume_frame,
            from_=0,
            to=100,
            orient=tk.HORIZONTAL,
            variable=self.volume,
            command=self.on_volume_change
        )
        volume_scale.pack(fill=tk.X)
        
        # ウィンドウ設定を適用
        self.master.wm_attributes("-topmost", self.is_topmost)
        pos = self.config["window"]["position"]
        size = self.config["window"]["size"]
        self.master.geometry(f"{size['width']}x{size['height']}+{pos['x']}+{pos['y']}")
        
        # ウィンドウ位置の変更を監視（デバウンス用）
        self._window_configure_timer = None
        self.master.bind("<Configure>", self.on_window_configure)
        
    def ensure_csv_file(self):
        """CSVファイルが存在しない場合、新規作成"""
        if not os.path.exists(self.csv_file):
            with open(self.csv_file, mode="w", newline="", encoding="shift_jis") as file:
                writer = csv.writer(file)
                writer.writerow([
                    "タイムスタンプ",
                    "開始時刻",
                    "リセット時刻",
                    "中断時刻",
                    "状態",
                    "カウント",
                    "完了数",
                ])
    
    def toggle_timer(self):
        """タイマーの開始/停止を切り替え"""
        if not self.timer_running:
            self.timer_running = True
            self.start_button.config(text="一時停止")
            self.sound_manager.play_start_sound()
            
            # タイマー開始時刻を記録
            self.start_time = datetime.now()
            self.log_pomodoro(start_time=self.start_time)
            
            self._start_countdown(
                self.work_seconds
                if self.current_timer == "work"
                else self.break_seconds
            )
        else:
            self.timer_running = False
            self._cancel_countdown()
            self.start_button.config(text="開始")
            
            # タイマー中断時刻を記録
            interruption_time = datetime.now()
            self.log_pomodoro(interruption_time=interruption_time)
    
    def reset_timer(self):
        """タイマーをリセット"""
        self.timer_running = False
        self._cancel_countdown()
        self.start_button.config(text="開始")
        self.current_timer = "work"
        self.work_seconds = self.config["timer"]["work_time"] * 60
        self.break_seconds = self.config["timer"]["break_time"] * 60
        
        # リセット時刻を記録
        reset_time = datetime.now()
        self.log_pomodoro(reset_time=reset_time)
        
        self.update_timer_label(self.work_seconds)
    
    def _should_play_reminder(self, timer_seconds):
        """リマインダー音を再生すべきかどうかを判定"""
        if self.current_timer != "work":
            return False
        
        total_work_seconds = self.config["timer"]["work_time"] * 60
        remaining_seconds = timer_seconds % total_work_seconds
        reminder_count = self.config["timer"]["reminder_interval"]
        
        # 作業時間を「回数 + 1」等分し、開始・終了を除いた内側の各地点で音を鳴らす
        reminder_points = {
            total_work_seconds * i // (reminder_count + 1)
            for i in range(1, reminder_count + 1)
        }
        return remaining_seconds in reminder_points
    
    def _switch_timer(self):
        """タイマーをwork/break間で切り替え"""
        self.sound_manager.play_start_sound()
        
        if self.current_timer == "work":
            # work → break
            self.current_timer = "break"
            self.break_seconds = self.config["timer"]["break_time"] * 60
            self.work_count += 1
            self.pomodoro_count += 1
            self.update_pomodoro_label()
            next_seconds = self.break_seconds
        else:
            # break → work
            self.current_timer = "work"
            self.work_seconds = self.config["timer"]["work_time"] * 60
            self.break_count += 1
            next_seconds = self.work_seconds
        
        # タイマー開始時刻を記録
        self.start_time = datetime.now()
        self.log_pomodoro(start_time=self.start_time)
        
        # タイマーの文字色を更新
        self.update_timer_color()
        
        # 次のタイマーを開始
        self._start_countdown(next_seconds)
    
    def _cancel_countdown(self):
        """予約済みのカウントダウンを取り消す"""
        # 取り消しと行き違いで実行された古い予約も、世代の不一致で無視される
        self._countdown_generation += 1
        if self._countdown_after_id is not None:
            self.master.after_cancel(self._countdown_after_id)
            self._countdown_after_id = None
    
    def _start_countdown(self, timer_seconds):
        """以前の予約を取り消してからカウントダウンを開始"""
        self._cancel_countdown()
        self.countdown(timer_seconds, self._countdown_generation)
    
    def countdown(self, timer_seconds, generation):
        """カウントダウンを実行"""
        if not self.timer_running or generation != self._countdown_generation:
            return
        
        self._countdown_after_id = None
        if timer_seconds > 0:
            minutes, seconds = divmod(timer_seconds, 60)
            self.update_timer_label(minutes, seconds)
            
            if self.current_timer == "work":
                self.work_seconds = timer_seconds - 1
                if self._should_play_reminder(timer_seconds - 1):
                    self.sound_manager.play_reminder_sound()
            else:
                self.break_seconds = timer_seconds - 1
                
            self._countdown_after_id = self.master.after(
                1000, self.countdown, timer_seconds - 1, generation
            )
            
        else:
            self._switch_timer()
    
    def update_timer_label(self, total_seconds, seconds=None):
        """タイマーのラベルを更新
        
        Args:
            total_seconds: 秒数のみが渡された場合の総秒数、または分と秒が別々に渡された場合の分
            seconds: 秒数（オプション）
        """
        if seconds is None:
            # 秒数のみが渡された場合
            minutes = total_seconds // 60
            seconds = total_seconds % 60
        else:
            # 分と秒が別々に渡された場合
            minutes = total_seconds
        self.timer_label.config(text=f"{minutes:02d}:{seconds:02d}")
    
    def update_timer_color(self):
        """タイマーの文字色を更新"""
        self.timer_label.config(
            foreground="black" if self.current_timer == "work" else "blue"
        )
    
    def update_pomodoro_label(self):
        """ポモドーロのループ回数のラベルを更新"""
        self.pomodoro_label.config(text=f"{self.pomodoro_count}ﾎﾟﾓﾄﾞｰﾛ終了")
        
    def edit_pomodoro_count(self):
        """ポモドーロカウントを編集"""
        dialog = tk.Toplevel(self.master)
        dialog.title("ポモドーロカウント編集")
        dialog.geometry("250x120")
        dialog.resizable(False, False)
        
        # メインフレーム
        main_frame = ttk.Frame(dialog, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # カウント入力
        count_frame = ttk.Frame(main_frame)
        count_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(count_frame, text="カウント:").pack(side=tk.LEFT)
        count_var = tk.StringVar(value=str(self.pomodoro_count))
        count_entry = ttk.Entry(count_frame, textvariable=count_var, width=10)
        count_entry.pack(side=tk.LEFT, padx=5)
        
        # ボタンフレーム
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=10)
        
        def save_count():
            try:
                new_count = int(count_var.get())
                if new_count < 0:
                    raise ValueError("カウントは0以上の値を入力してください")
                    
                self.pomodoro_count = new_count
                self.work_count = new_count + 1
                self.break_count = new_count + 1
                self.update_pomodoro_label()
                self.log_pomodoro(count_edit_time=datetime.now())
                dialog.destroy()
                
            except ValueError as e:
                tk.messagebox.showerror("エラー", str(e))
        
        ttk.Button(
            button_frame,
            text="キャンセル",
            command=dialog.destroy
        ).pack(side=tk.RIGHT)
        
        ttk.Button(
            button_frame,
            text="保存",
            command=save_count
        ).pack(side=tk.RIGHT, padx=5)
        
        # モーダルウィンドウとして表示
        dialog.transient(self.master)
        dialog.grab_set()
        count_entry.focus()
        
    def reset_pomodoro_count(self):
        """ポモドーロカウントをリセット"""
        if tk.messagebox.askyesno("確認", "ポモドーロカウントをリセットしますか？"):
            self.pomodoro_count = 0
            self.work_count = 1
            self.break_count = 1
            self.update_pomodoro_label()
            self.log_pomodoro(count_edit_time=datetime.now())
    
    def toggle_topmost(self):
        """最前面表示を切り替え"""
        self.is_topmost = not self.is_topmost
        self.master.wm_attributes("-topmost", self.is_topmost)
        self.topmost_button.config(
            text="最前面：オン" if self.is_topmost else "最前面：オフ"
        )
        # 設定を保存
        self.config["window"]["topmost"] = self.is_topmost
        save_config(self.config)
    
    def toggle_sound_mode(self):
        """音声モードを切り替え"""
        is_beep = self.sound_manager.toggle_sound_mode()
        self.sound_mode_button.config(
            text="音声：ビープ音" if is_beep else "音声：WAV"
        )
        # 設定を保存
        self.config["sound"]["use_beep"] = is_beep
        save_config(self.config)
    
    def on_volume_change(self, value):
        """音量が変更された時の処理"""
        volume = int(float(value))
        # set_volume内で設定保存を行うように変更
        self.sound_manager.set_volume(volume, save_config)
    
    def show_settings(self):
        """設定ウィンドウを表示"""
        TimerSettingsWindow(self.master, self.config, self.apply_settings)
    
    def apply_settings(self, new_config):
        """新しい設定を適用"""
        self.config = new_config
        save_config(self.config)
        
        # タイマーをリセット
        self.reset_timer()
    
    def on_window_configure(self, event):
        """ウィンドウの位置が変更された時の処理（デバウンス付き）"""
        if event.widget == self.master:
            # 既存のタイマーをキャンセル
            if self._window_configure_timer:
                self.master.after_cancel(self._window_configure_timer)
            
            # 500ms後に設定を保存（デバウンス）
            self._window_configure_timer = self.master.after(500, self._save_window_config)
    
    def _save_window_config(self):
        """ウィンドウの設定を保存"""
        geometry = self.master.geometry()
        width, height, x, y = map(int, geometry.replace("+", "x").split("x"))
        
        # 設定を更新
        self.config["window"]["position"] = {"x": x, "y": y}
        self.config["window"]["size"] = {"width": width, "height": height}
        save_config(self.config)
    
    def log_pomodoro(self, start_time=None, reset_time=None, interruption_time=None,
                     count_edit_time=None):
        """ポモドーロの状態をログに記録
        
        「カウント」は作業・休憩の通し番号、「完了数」はその時点で完了したポモドーロ数。
        """
        if start_time:
            # タイマー開始時の記録
            timer_type = "work" if self.current_timer == "work" else "break"
            count = self.work_count if self.current_timer == "work" else self.break_count
            row = [
                start_time.strftime("%Y-%m-%d %H:%M:%S"),
                start_time.strftime("%H:%M:%S"),
                "",
                "",
                timer_type,
                count,
            ]
        elif reset_time:
            # リセットボタン押下時の記録
            row = [
                reset_time.strftime("%Y-%m-%d %H:%M:%S"),
                "",
                reset_time.strftime("%H:%M:%S"),
                "",
                "",
                self.pomodoro_count,
            ]
        elif interruption_time:
            # ポモドーロ中断時の記録
            timer_type = "work" if self.current_timer == "work" else "break"
            count = self.work_count if self.current_timer == "work" else self.break_count
            row = [
                interruption_time.strftime("%Y-%m-%d %H:%M:%S"),
                "",
                "",
                interruption_time.strftime("%H:%M:%S"),
                timer_type,
                count,
            ]
        elif count_edit_time:
            # 完了数を手動で編集・リセットした時の記録
            row = [
                count_edit_time.strftime("%Y-%m-%d %H:%M:%S"),
                "",
                "",
                "",
                "count_edit",
                self.pomodoro_count,
            ]
        else:
            return  # 記録する情報がない場合は何もしない
        
        row.append(self.pomodoro_count)
        
        try:
            with open(self.csv_file, mode="a", newline="", encoding="shift_jis") as file:
                writer = csv.writer(file)
                writer.writerow(row)
        except Exception as e:
            logger.error(f"ログの書き込みに失敗: {e}")
    
    def get_today_pomodoro_count(self):
        """当日の完了ポモドーロ数を取得"""
        today = datetime.now().strftime("%Y-%m-%d")
        completed = 0
        last_work_number = None  # 旧形式の行で、直前の作業の通し番号
        
        try:
            if not os.path.exists(self.csv_file):
                return 0
            
            with open(self.csv_file, mode="r", newline="", encoding="shift_jis") as file:
                rows = list(csv.reader(file))
        except Exception as e:
            logger.error(f"ログの読み込みに失敗: {e}")
            return 0
        
        # ヘッダーをスキップし、古い行から順に最新の完了数を求める
        for row in rows[1:]:
            if len(row) < 6 or not row[0].startswith(today):
                continue
            try:
                if len(row) > 6:
                    completed = int(row[6])
                    last_work_number = None
                    continue
                
                # 完了数の列がない旧形式は、行の種類ごとにカウントの意味が異なる
                number = int(row[5])
                if row[4] == "work":
                    # 通し番号nの作業は開始・中断しただけで、完了はn-1件
                    completed = number - 1
                    last_work_number = number
                elif row[4] == "break":
                    # 休憩に入った時点で、直前の作業が完了している
                    completed = number if last_work_number is None else last_work_number
                else:
                    # リセット行には完了数が記録されている
                    completed = number
            except ValueError:
                logger.warning(f"無効なカウント値を検出: {row[5:]}")
        
        return max(completed, 0)

def main():
    root = tk.Tk()
    app = PomodoroTimer(root)
    root.mainloop()

if __name__ == "__main__":
    main()
