"""画像変換ソフト v2.1 (PNG / JPEG / GIF / WebP / BMP 相互変換)

ワンタッチ設計:
  1. input フォルダに画像を入れる (またはドラッグ＆ドロップ / ファイルを追加)
  2. 変換先の形式を選ぶ
  3. 「変換する」を押す → output フォルダに出力される
変換はバックグラウンドスレッドで実行し、画面は固まらない。

v2.1 の追加:
  - 一覧の右にプレビュー欄 (大きなサムネイル + ファイル名/形式/サイズ/容量)
  - 「選択中: ファイル名」表示 (複数選択時は件数と先頭の名前)
  - 「変換中:」欄に変換中の画像サムネイルと名前・件数を表示し、
    一覧でもその行が選択・スクロールされる
"""
from __future__ import annotations

import io
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image

from convert_core import FORMATS, convert_image

# ドラッグ＆ドロップ (tkinterdnd2 が無い環境では自動で無効化)
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except Exception:
    DND_AVAILABLE = False

SUPPORTED_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
SUPPORTED_IN = (("画像ファイル", "*.png *.jpg *.jpeg *.gif *.webp *.bmp"),
                ("すべてのファイル", "*.*"))

PREVIEW_BOX = 208   # プレビューの最大サイズ (px)
NOW_BOX = 72        # 「変換中」サムネイルの最大サイズ (px)


def app_dir() -> str:
    """exe (または .py) のあるフォルダ"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


def load_image_info(path: str):
    """(形式, 幅, 高さ, フレーム数) を返す。開けなければ例外。"""
    with Image.open(path) as im:
        n_frames = int(getattr(im, "n_frames", 1) or 1)
        return im.format or "?", im.size[0], im.size[1], n_frames


def make_thumb_png(path: str, box: int) -> bytes:
    """先頭フレームのサムネイルを PNG バイト列で返す (アスペクト維持)。"""
    with Image.open(path) as im:
        im.seek(0)
        frame = im.convert("RGBA")
    frame.thumbnail((box, box), Image.LANCZOS)
    bg = Image.new("RGBA", frame.size, (238, 238, 238, 255))
    bg.alpha_composite(frame)
    buf = io.BytesIO()
    bg.convert("RGB").save(buf, "PNG")
    return buf.getvalue()


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("画像変換ソフト")
        root.geometry("940x880")
        root.minsize(860, 800)

        base = app_dir()
        self.input_dir_default = os.path.join(base, "input")
        self.output_dir_default = os.path.join(base, "output")
        os.makedirs(self.input_dir_default, exist_ok=True)
        os.makedirs(self.output_dir_default, exist_ok=True)

        self.folder_files: list[str] = []   # 入力フォルダから自動検出したファイル
        self.extra_files: list[str] = []    # 個別に追加したファイル
        self.events: queue.Queue = queue.Queue()
        self.converting = False
        self.preview_photo = None           # GC 防止に保持
        self.now_photo = None

        style = ttk.Style(root)
        style.configure("Step.TLabelframe.Label", font=("", 11, "bold"))
        style.configure("Fmt.TRadiobutton", font=("", 13, "bold"), padding=6)
        style.configure("Big.TButton", font=("", 14, "bold"), padding=10)
        style.configure("Head.TLabel", font=("", 10, "bold"))

        main = ttk.Frame(root, padding=10)
        main.pack(fill="both", expand=True)

        # ===== 1. 変換したい画像 (一覧 + プレビュー) =====
        step1 = ttk.LabelFrame(main, text="1. 変換したい画像", padding=8,
                               style="Step.TLabelframe")
        step1.pack(fill="both", expand=True, pady=(0, 8))

        row = ttk.Frame(step1)
        row.pack(fill="x")
        ttk.Label(row, text="入力フォルダ:").pack(side="left")
        self.in_var = tk.StringVar(value=self.input_dir_default)
        ttk.Entry(row, textvariable=self.in_var).pack(
            side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="参照", command=self.choose_in).pack(side="left")
        ttk.Button(row, text="開く", command=self.open_in).pack(side="left", padx=(6, 0))

        list_frame = ttk.Frame(step1)
        list_frame.pack(fill="both", expand=True, pady=(6, 4))

        list_left = ttk.Frame(list_frame)
        list_left.pack(side="left", fill="both", expand=True)
        self.listbox = tk.Listbox(list_left, selectmode="extended",
                                  activestyle="dotbox", height=22)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(list_left, command=self.listbox.yview)
        sb.pack(side="right", fill="y")
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.bind("<<ListboxSelect>>", lambda e: self.update_preview())
        self.listbox.bind("<Double-Button-1>", lambda e: self.update_preview())

        # --- プレビュー欄 ---
        prev = ttk.Frame(list_frame, width=292)
        prev.pack(side="right", fill="y", padx=(8, 0))
        prev.pack_propagate(False)
        self.sel_header = ttk.Label(prev, text="選択中: なし", style="Head.TLabel",
                                    wraplength=284, justify="left")
        self.sel_header.pack(anchor="w", fill="x")
        img_box = tk.Frame(prev, width=PREVIEW_BOX + 4, height=PREVIEW_BOX + 4,
                           relief="sunken", borderwidth=1, bg="#eeeeee")
        img_box.pack(anchor="center", pady=(4, 4))
        img_box.pack_propagate(False)
        self.preview_label = tk.Label(img_box, bg="#eeeeee",
                                      text="画像を選択すると\nここにプレビューが出ます",
                                      justify="center")
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        self.info_label = ttk.Label(prev, text="", wraplength=284, justify="left")
        self.info_label.pack(anchor="w", fill="x")

        btns = ttk.Frame(step1)
        btns.pack(fill="x")
        ttk.Button(btns, text="ファイルを追加", command=self.add_files).pack(side="left")
        ttk.Button(btns, text="選択を削除", command=self.remove_selected).pack(
            side="left", padx=6)
        ttk.Button(btns, text="すべて消す", command=self.clear_files).pack(side="left")
        ttk.Button(btns, text="入力フォルダを読み直す", command=self.rescan).pack(
            side="left", padx=6)
        if DND_AVAILABLE:
            ttk.Label(step1, text="※ 画像ファイルやフォルダをこの画面にドラッグ＆ドロップでも追加できます",
                      foreground="gray").pack(anchor="w", pady=(4, 0))

        # ===== 2. 変換先の形式 =====
        step2 = ttk.LabelFrame(main, text="2. 変換先の形式", padding=8,
                               style="Step.TLabelframe")
        step2.pack(fill="x", pady=(0, 8))

        fmt_row = ttk.Frame(step2)
        fmt_row.pack(fill="x")
        self.fmt_var = tk.StringVar(value="PNG")
        for name in FORMATS.keys():
            ttk.Radiobutton(fmt_row, text=name, value=name, variable=self.fmt_var,
                            style="Fmt.TRadiobutton",
                            command=self.update_quality_state).pack(side="left", padx=4)

        q_row = ttk.Frame(step2)
        q_row.pack(fill="x", pady=(6, 0))
        ttk.Label(q_row, text="画質 (JPEG / WebP のみ):").pack(side="left")
        self.quality_var = tk.IntVar(value=90)
        self.quality_scale = ttk.Scale(q_row, from_=1, to=100,
                                       variable=self.quality_var,
                                       orient="horizontal", length=160)
        self.quality_scale.pack(side="left", padx=6)
        self.quality_label = ttk.Label(q_row, text="90")
        self.quality_label.pack(side="left")
        self.quality_var.trace_add(
            "write", lambda *_: self.quality_label.config(
                text=str(int(self.quality_var.get()))))
        self.update_quality_state()

        # ===== 3. 出力フォルダ =====
        step3 = ttk.LabelFrame(main, text="3. 出力フォルダ", padding=8,
                               style="Step.TLabelframe")
        step3.pack(fill="x", pady=(0, 8))
        row3 = ttk.Frame(step3)
        row3.pack(fill="x")
        ttk.Label(row3, text="出力フォルダ:").pack(side="left")
        self.out_var = tk.StringVar(value=self.output_dir_default)
        ttk.Entry(row3, textvariable=self.out_var).pack(
            side="left", fill="x", expand=True, padx=6)
        ttk.Button(row3, text="参照", command=self.choose_out).pack(side="left")
        ttk.Button(row3, text="開く", command=self.open_out).pack(side="left", padx=(6, 0))

        # ===== 変換ボタン / 進捗 =====
        self.convert_btn = ttk.Button(main, text="変換する", style="Big.TButton",
                                      command=self.run_convert)
        self.convert_btn.pack(fill="x", pady=(0, 6))

        self.progress = ttk.Progressbar(main, mode="determinate")
        self.progress.pack(fill="x")
        status_row = ttk.Frame(main)
        status_row.pack(fill="x", pady=(4, 4))
        self.status = ttk.Label(status_row, text="")
        self.status.pack(side="left")
        ttk.Button(status_row, text="出力フォルダを開く",
                   command=self.open_out).pack(side="right")

        # ===== 変換中表示 =====
        now_frame = ttk.Frame(main)
        now_frame.pack(fill="x", pady=(0, 4))
        ttk.Label(now_frame, text="変換中:", style="Head.TLabel").pack(side="left")
        now_img_box = tk.Frame(now_frame, width=NOW_BOX + 4, height=NOW_BOX + 4,
                               relief="sunken", borderwidth=1, bg="#eeeeee")
        now_img_box.pack(side="left", padx=(6, 6))
        now_img_box.pack_propagate(False)
        self.now_label_img = tk.Label(now_img_box, bg="#eeeeee", text="")
        self.now_label_img.place(relx=0.5, rely=0.5, anchor="center")
        self.now_name = ttk.Label(now_frame, text="（変換は始まっていません）")
        self.now_name.pack(side="left")
        self.now_count = ttk.Label(now_frame, text="")
        self.now_count.pack(side="left", padx=(8, 0))

        # ===== ログ =====
        log_frame = ttk.Frame(main)
        log_frame.pack(fill="both", expand=True)
        self.log = tk.Text(log_frame, height=6, state="disabled", wrap="word")
        self.log.pack(side="left", fill="both", expand=True)
        lsb = ttk.Scrollbar(log_frame, command=self.log.yview)
        lsb.pack(side="right", fill="y")
        self.log.config(yscrollcommand=lsb.set)

        # ドラッグ＆ドロップ登録
        if DND_AVAILABLE:
            for w in (self.listbox, self.root):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.on_drop)
                except Exception:
                    pass

        self.rescan()
        self.root.after(100, self.poll_events)

    # ---------- ファイル一覧 ----------
    @property
    def files(self) -> list[str]:
        return self.folder_files + self.extra_files

    def refresh_list(self):
        self.listbox.delete(0, "end")
        for p in self.files:
            self.listbox.insert("end", os.path.basename(p))
        if not self.converting:
            n = len(self.files)
            self.status.config(
                text=(f"{n} 件の画像が変換対象です" if n
                      else "入力フォルダに画像を入れてください（または「ファイルを追加」）"))
        # 選択が無ければ先頭を選んでプレビューを出す
        if self.files and not self.listbox.curselection():
            self.listbox.selection_set(0)
            self.listbox.see(0)
        self.update_preview()

    def rescan(self):
        d = self.in_var.get().strip()
        found = []
        if d and os.path.isdir(d):
            for name in sorted(os.listdir(d)):
                p = os.path.join(d, name)
                if os.path.isfile(p) and name.lower().endswith(SUPPORTED_EXTS):
                    found.append(p)
        self.folder_files = found
        # 入力フォルダ内のファイルが個別追加にも入っていたら重複を除く
        self.extra_files = [p for p in self.extra_files if p not in found]
        self.refresh_list()

    def add_files(self):
        paths = filedialog.askopenfilenames(title="画像ファイルを選択",
                                            filetypes=SUPPORTED_IN)
        for p in paths:
            self.add_one(p)
        self.refresh_list()

    def add_one(self, p: str):
        p = os.path.normpath(p)
        if not os.path.isfile(p):
            return
        if not p.lower().endswith(SUPPORTED_EXTS):
            return
        if p not in self.folder_files and p not in self.extra_files:
            self.extra_files.append(p)

    def remove_selected(self):
        all_files = self.files
        sel = set(self.listbox.curselection())
        removed = {all_files[i] for i in sel if i < len(all_files)}
        self.folder_files = [p for p in self.folder_files if p not in removed]
        self.extra_files = [p for p in self.extra_files if p not in removed]
        self.refresh_list()

    def clear_files(self):
        self.folder_files = []
        self.extra_files = []
        self.refresh_list()

    def on_drop(self, event):
        try:
            paths = self.root.tk.splitlist(event.data)
        except Exception:
            paths = []
        for p in paths:
            if os.path.isdir(p):
                self.in_var.set(p)
                self.rescan()
            else:
                self.add_one(p)
        self.refresh_list()

    # ---------- プレビュー ----------
    def _selected_paths(self) -> list[str]:
        all_files = self.files
        return [all_files[i] for i in self.listbox.curselection()
                if i < len(all_files)]

    def update_preview(self, path: str | None = None):
        """選択中の先頭ファイル (または指定パス) をプレビューに表示する。"""
        if path is None:
            sel = self._selected_paths()
            if not sel:
                self.sel_header.config(text="選択中: なし")
                self.preview_photo = None
                self.preview_label.config(
                    image="", text="画像を選択すると\nここにプレビューが出ます")
                self.info_label.config(text="")
                return
            path = sel[0]
            name = os.path.basename(path)
            if len(sel) > 1:
                self.sel_header.config(
                    text=f"{len(sel)} 件選択中（先頭: {name}）")
            else:
                self.sel_header.config(text=f"選択中: {name}")
        else:
            self.sel_header.config(text=f"選択中: {os.path.basename(path)}")

        try:
            fmt, w, h, n_frames = load_image_info(path)
            data = make_thumb_png(path, PREVIEW_BOX)
            self.preview_photo = tk.PhotoImage(data=data)
            self.preview_label.config(image=self.preview_photo, text="")
            lines = [
                f"ファイル名: {os.path.basename(path)}",
                f"形式: {fmt}",
                f"サイズ: {w} × {h} px",
                f"ファイルサイズ: {human_size(os.path.getsize(path))}",
            ]
            if n_frames > 1:
                lines.append(f"アニメーション（{n_frames} フレーム）")
            self.info_label.config(text="\n".join(lines))
        except Exception as e:
            self.preview_photo = None
            self.preview_label.config(
                image="", text=f"プレビューできません\n({e})")
            self.info_label.config(
                text=f"ファイル名: {os.path.basename(path)}\n"
                     f"プレビューできない画像です: {e}")

    def show_now_converting(self, src: str, i: int, total: int):
        """「変換中:」欄と一覧の選択行を、変換中のファイルに合わせる。"""
        self.now_name.config(text=os.path.basename(src))
        self.now_count.config(text=f"（{i} / {total} 件目）")
        try:
            data = make_thumb_png(src, NOW_BOX)
            self.now_photo = tk.PhotoImage(data=data)
            self.now_label_img.config(image=self.now_photo, text="")
        except Exception:
            self.now_photo = None
            self.now_label_img.config(image="", text="?")
        # 一覧でもその行を選択して見える位置へスクロール
        all_files = self.files
        if src in all_files:
            idx = all_files.index(src)
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(idx)
            self.listbox.see(idx)
            self.update_preview(src)

    def clear_now_converting(self, text="（変換は始まっていません）"):
        self.now_photo = None
        self.now_label_img.config(image="", text="")
        self.now_name.config(text=text)
        self.now_count.config(text="")

    # ---------- フォルダ選択 / 開く ----------
    def choose_in(self):
        d = filedialog.askdirectory(title="入力フォルダを選択")
        if d:
            self.in_var.set(d)
            self.rescan()

    def choose_out(self):
        d = filedialog.askdirectory(title="出力フォルダを選択")
        if d:
            self.out_var.set(d)

    def _open_folder(self, path: str):
        if not path:
            return
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)  # noqa: S606 (Windows 専用 GUI)
        except Exception as e:
            self.log_line(f"フォルダを開けませんでした: {path} ({e})")

    def open_in(self):
        self._open_folder(self.in_var.get().strip())

    def open_out(self):
        self._open_folder(self.out_var.get().strip())

    # ---------- 画質スライダー ----------
    def update_quality_state(self):
        state = "normal" if self.fmt_var.get() in ("JPEG", "WebP") else "disabled"
        try:
            self.quality_scale.config(state=state)
        except Exception:
            pass

    # ---------- ログ ----------
    def log_line(self, text: str):
        self.log.config(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    # ---------- 変換 ----------
    def run_convert(self):
        if self.converting:
            return
        targets = list(self.files)
        if not targets:
            self.status.config(text="変換する画像がありません。入力フォルダに画像を入れてください")
            return
        out_dir = self.out_var.get().strip() or self.output_dir_default
        os.makedirs(out_dir, exist_ok=True)
        fmt = self.fmt_var.get()
        quality = int(self.quality_var.get())
        self.converting = True
        self.convert_btn.config(state="disabled")
        self.progress.config(maximum=len(targets), value=0)
        self.status.config(text=f"変換中... 0/{len(targets)}")
        self.log_line(f"--- 変換開始: {len(targets)} 件 → {fmt} (出力: {out_dir}) ---")
        t = threading.Thread(target=self.worker,
                             args=(targets, out_dir, fmt, quality), daemon=True)
        t.start()

    def worker(self, targets, out_dir, fmt, quality):
        ok = ng = 0
        for i, src in enumerate(targets, 1):
            self.events.put(("start", i, len(targets), src))
            try:
                dst = convert_image(src, out_dir, fmt, quality)
                ok += 1
                msg = f"{os.path.basename(src)} → {os.path.basename(dst)}"
            except Exception as e:  # 1件失敗しても続行
                ng += 1
                msg = f"{os.path.basename(src)} → 失敗: {e}"
            self.events.put(("progress", i, len(targets), src, msg))
        self.events.put(("done", ok, ng))

    def poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "start":
                    _, i, total, src = ev
                    self.progress.config(value=i - 1)
                    self.status.config(
                        text=f"変換中... {i}/{total}  {os.path.basename(src)}")
                    self.show_now_converting(src, i, total)
                elif ev[0] == "progress":
                    _, i, total, src, msg = ev
                    self.progress.config(value=i)
                    self.status.config(
                        text=f"変換中... {i}/{total}  {os.path.basename(src)}")
                    self.log_line(msg)
                elif ev[0] == "done":
                    _, ok, ng = ev
                    self.converting = False
                    self.convert_btn.config(state="normal")
                    self.status.config(text=f"完了: 成功 {ok} 件 / 失敗 {ng} 件")
                    self.log_line(f"--- 完了: 成功 {ok} 件 / 失敗 {ng} 件 ---")
                    self.clear_now_converting("（変換は完了しました）")
        except queue.Empty:
            pass
        self.root.after(100, self.poll_events)


def main():
    if DND_AVAILABLE:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
