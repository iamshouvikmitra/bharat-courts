"""Cross-platform Tkinter desktop application to manage court case rules and settings."""

from __future__ import annotations

import base64
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk
from typing import Any

from bharat_courts.captcha.base import CaptchaSolver
from bharat_courts.districtcourts.config_db import CourtCaseConfigDB, FieldRule
from bharat_courts.districtcourts.parser import CaptchaError

FIELDS = [
    ("court_complex", "Court Complex"),
    ("case_number", "Case Number"),
    ("case_stage", "Case Stage"),
    ("court_number_and_judge", "Court Number & Judge"),
]


class FallbackGuiCaptchaSolver(CaptchaSolver):
    """Solver wrapping OCR with GUI manual fallback after 5 failed attempts."""

    def __init__(
        self,
        primary_solver: CaptchaSolver,
        gui_prompt_callback: Callable[[bytes], str] | None = None,
        enabled: bool = True,
        court_name: str = "",
    ):
        self.primary_solver = primary_solver
        self.gui_prompt_callback = gui_prompt_callback
        self.enabled = enabled
        self.court_name = court_name
        self.failed_attempts = 0

    def reset_for_court(self, court_name: str = "") -> None:
        self.court_name = court_name
        self.failed_attempts = 0

    def record_failure(self) -> None:
        self.failed_attempts += 1

    async def solve(self, image_bytes: bytes) -> str:
        if self.enabled and self.failed_attempts >= 5:
            if self.gui_prompt_callback:
                res = self.gui_prompt_callback(image_bytes)
                if hasattr(res, "__await__"):
                    res = await res
                if not res:
                    raise CaptchaError("User skipped manual CAPTCHA")
                return str(res).strip()
            raise CaptchaError("Automated CAPTCHA failed and no manual prompt available")

        return await self.primary_solver.solve(image_bytes)


class ManualCaptchaDialog(tk.Toplevel):
    """Modal dialog displaying CAPTCHA image with text input."""

    def __init__(self, parent, image_bytes: bytes, court_name: str = ""):
        super().__init__(parent)
        self.title("CAPTCHA Required")
        self.geometry("400x260")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.result: str | None = None

        frame = ttk.Frame(self, padding="15")
        frame.pack(fill="both", expand=True)

        info_text = (
            f"Automatic recognition failed for:\n{court_name or 'Current Court'}\n"
            "Please enter the code shown below:"
        )
        ttk.Label(frame, text=info_text, justify="center", font=("TkDefaultFont", 9, "bold")).pack(
            pady=(0, 10)
        )

        self.photo_image: tk.PhotoImage | None = None
        try:
            b64_img = base64.b64encode(image_bytes).decode("ascii")
            self.photo_image = tk.PhotoImage(data=b64_img)
            img_label = ttk.Label(frame, image=self.photo_image)
            img_label.pack(pady=5)
        except Exception as ex:
            ttk.Label(frame, text=f"[CAPTCHA image error: {ex}]").pack(pady=5)

        self.captcha_var = tk.StringVar()
        self.entry = ttk.Entry(
            frame,
            textvariable=self.captcha_var,
            width=20,
            font=("TkDefaultFont", 12),
            justify="center",
        )
        self.entry.pack(pady=8)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda e: self._on_submit())

        btn_box = ttk.Frame(frame)
        btn_box.pack(pady=10)
        ttk.Button(btn_box, text="Submit", command=self._on_submit).pack(side="left", padx=5)
        ttk.Button(btn_box, text="Skip Court", command=self._on_skip).pack(side="left", padx=5)

    def _on_submit(self) -> None:
        val = self.captcha_var.get().strip()
        if not val:
            messagebox.showwarning(
                "Validation", "Please enter the CAPTCHA text or click Skip.", parent=self
            )
            return
        self.result = val
        self.destroy()

    def _on_skip(self) -> None:
        self.result = None
        self.destroy()



class RuleDialog(tk.Toplevel):
    """Modal dialog to add or edit a rule."""

    def __init__(self, parent, rule: FieldRule | None = None, field_name: str = "court_complex"):
        super().__init__(parent)
        self.title("Edit Rule" if rule else "Add Rule")
        self.geometry("450x300")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.rule = rule
        self.result: dict[str, Any] | None = None
        self.field_name = rule.field_name if rule else field_name

        frame = ttk.Frame(self, padding="15")
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Pattern:").grid(row=0, column=0, sticky="w", pady=4)
        self.pattern_var = tk.StringVar(value=rule.pattern if rule else "")
        ttk.Entry(frame, textvariable=self.pattern_var, width=35).grid(row=0, column=1, pady=4)

        ttk.Label(frame, text="Replacement:").grid(row=1, column=0, sticky="w", pady=4)
        self.repl_var = tk.StringVar(value=rule.replacement if rule else "")
        ttk.Entry(frame, textvariable=self.repl_var, width=35).grid(row=1, column=1, pady=4)

        ttk.Label(frame, text="Priority:").grid(row=2, column=0, sticky="w", pady=4)
        self.prio_var = tk.IntVar(value=rule.priority if rule else 100)
        ttk.Spinbox(frame, from_=1, to=1000, textvariable=self.prio_var, width=10).grid(
            row=2, column=1, sticky="w", pady=4
        )

        self.is_regex_var = tk.BooleanVar(value=rule.is_regex if rule else True)
        ttk.Checkbutton(frame, text="Is Regular Expression", variable=self.is_regex_var).grid(
            row=3, column=1, sticky="w", pady=4
        )

        ttk.Label(frame, text="Description:").grid(row=4, column=0, sticky="w", pady=4)
        self.desc_var = tk.StringVar(value=rule.description if rule else "")
        ttk.Entry(frame, textvariable=self.desc_var, width=35).grid(row=4, column=1, pady=4)

        btn_box = ttk.Frame(frame)
        btn_box.grid(row=5, column=0, columnspan=2, pady=15)
        ttk.Button(btn_box, text="Save", command=self._on_save).pack(side="left", padx=5)
        ttk.Button(btn_box, text="Cancel", command=self.destroy).pack(side="left", padx=5)

    def _on_save(self):
        pat = self.pattern_var.get().strip()
        repl = self.repl_var.get().strip()
        if not pat:
            messagebox.showerror("Validation Error", "Pattern cannot be empty.", parent=self)
            return

        self.result = {
            "field_name": self.field_name,
            "pattern": pat,
            "replacement": repl,
            "priority": self.prio_var.get(),
            "is_regex": self.is_regex_var.get(),
            "description": self.desc_var.get().strip(),
        }
        self.destroy()


class CourtCaseConfigApp:
    """Tkinter Desktop UI for managing court case rules & settings."""

    def __init__(self, root: tk.Tk, db: CourtCaseConfigDB | None = None):
        self.root = root
        self.root.title("Court Case Configuration & Rules Manager")
        self.root.geometry("820x620")
        self.db = db or CourtCaseConfigDB()

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)

        # Settings Tab
        self._build_settings_tab()

        # Rules Tabs for each field
        self.rule_trees: dict[str, ttk.Treeview] = {}
        for field_key, field_label in FIELDS:
            self._build_field_rules_tab(field_key, field_label)

    def _build_settings_tab(self):
        tab = ttk.Frame(self.notebook, padding="15")
        self.notebook.add(tab, text="General Settings")

        # CSV Export
        ttk.Label(tab, text="CSV Export Settings", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 5)
        )
        self.csv_enabled_var = tk.BooleanVar(
            value=self.db.get_setting("enable_csv_export", "false").lower() in ("1", "true", "yes")
        )
        ttk.Checkbutton(tab, text="Enable CSV Export", variable=self.csv_enabled_var).pack(
            anchor="w", pady=2
        )

        p_frame = ttk.Frame(tab)
        p_frame.pack(fill="x", pady=2)
        ttk.Label(p_frame, text="CSV Output Path:").pack(side="left")
        self.csv_path_var = tk.StringVar(
            value=self.db.get_setting("csv_output_path", "found_cases.csv")
        )
        ttk.Entry(p_frame, textvariable=self.csv_path_var, width=40).pack(side="left", padx=10)

        ttk.Separator(tab, orient="horizontal").pack(fill="x", pady=15)

        # Microsoft Lists
        ttk.Label(tab, text="Microsoft Lists Settings", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 5)
        )
        l_frame = ttk.Frame(tab)
        l_frame.pack(fill="x", pady=2)
        ttk.Label(l_frame, text="Lists URL:").pack(side="left")
        self.ms_url_var = tk.StringVar(value=self.db.get_setting("ms_lists_url", ""))
        ttk.Entry(l_frame, textvariable=self.ms_url_var, width=55).pack(side="left", padx=10)

        self.auto_col_var = tk.BooleanVar(
            value=self.db.get_setting("ms_lists_auto_create_columns", "true").lower()
            in ("1", "true", "yes")
        )
        ttk.Checkbutton(
            tab,
            text="Auto-create missing columns in Microsoft List",
            variable=self.auto_col_var,
        ).pack(anchor="w", pady=4)

        ttk.Separator(tab, orient="horizontal").pack(fill="x", pady=15)

        # Title Template
        ttk.Label(tab, text="Title Template Settings", font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", pady=(0, 5)
        )
        t_frame = ttk.Frame(tab)
        t_frame.pack(fill="x", pady=2)
        self.title_tpl_var = tk.StringVar(
            value=self.db.get_setting(
                "title_template", "{court_complex} | {case_number} | {case_stage} | {parties}"
            )
        )
        self.title_tpl_var.trace_add("write", lambda *args: self._update_title_preview())
        ttk.Entry(t_frame, textvariable=self.title_tpl_var, width=65).pack(side="left")

        # Live Preview Panel
        prev_box = ttk.LabelFrame(tab, text="Live Title Preview", padding="10")
        prev_box.pack(fill="x", pady=10)
        self.preview_lbl = ttk.Label(prev_box, text="", font=("TkDefaultFont", 10, "italic"))
        self.preview_lbl.pack(anchor="w")
        self._update_title_preview()

        # Save Button
        ttk.Button(tab, text="Save Settings", command=self._save_settings).pack(pady=15)

    def _update_title_preview(self):
        sample = {
            "court_complex": "Maharashtra - Mumbai CMM Courts - Borivali, MM Court",
            "case_number": "CC/1234/2024",
            "case_stage": "APPEARANCE (HEARING)",
            "court_number_and_judge": "1-PRINCIPAL SENIOR CIVIL JUDGE",
            "parties": "Kaushik vs State of Maharashtra",
            "cnr_number": "MHMM010012342024",
        }
        res = self.db.format_title(sample, template=self.title_tpl_var.get())
        if hasattr(self, "preview_lbl"):
            self.preview_lbl.config(text=res)

    def _save_settings(self):
        self.db.set_setting("enable_csv_export", "true" if self.csv_enabled_var.get() else "false")
        self.db.set_setting("csv_output_path", self.csv_path_var.get().strip())
        self.db.set_setting("ms_lists_url", self.ms_url_var.get().strip())
        self.db.set_setting(
            "ms_lists_auto_create_columns", "true" if self.auto_col_var.get() else "false"
        )
        self.db.set_setting("title_template", self.title_tpl_var.get().strip())
        messagebox.showinfo("Saved", "Settings successfully saved to database!", parent=self.root)

    def _build_field_rules_tab(self, field_key: str, field_label: str):
        tab = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(tab, text=field_label)

        # Action Buttons
        btn_bar = ttk.Frame(tab)
        btn_bar.pack(fill="x", pady=(0, 5))
        ttk.Button(btn_bar, text="Add Rule", command=lambda: self._add_rule(field_key)).pack(
            side="left", padx=2
        )
        ttk.Button(btn_bar, text="Edit Rule", command=lambda: self._edit_rule(field_key)).pack(
            side="left", padx=2
        )
        ttk.Button(btn_bar, text="Delete Rule", command=lambda: self._delete_rule(field_key)).pack(
            side="left", padx=2
        )

        # Treeview Table
        cols = ("id", "priority", "pattern", "replacement", "is_regex", "description")
        tree = ttk.Treeview(tab, columns=cols, show="headings", height=12)
        tree.heading("id", text="ID")
        tree.heading("priority", text="Priority")
        tree.heading("pattern", text="Pattern")
        tree.heading("replacement", text="Replacement (Short)")
        tree.heading("is_regex", text="Regex?")
        tree.heading("description", text="Description")

        tree.column("id", width=40, anchor="center")
        tree.column("priority", width=60, anchor="center")
        tree.column("pattern", width=180)
        tree.column("replacement", width=140)
        tree.column("is_regex", width=60, anchor="center")
        tree.column("description", width=180)

        tree.pack(fill="both", expand=True)
        self.rule_trees[field_key] = tree
        self._load_rules_for_field(field_key)

        # Live Tester
        test_frame = ttk.LabelFrame(tab, text="Live Rule Tester", padding="8")
        test_frame.pack(fill="x", pady=10)

        ttk.Label(test_frame, text="Sample Input:").pack(side="left")
        test_in = ttk.Entry(test_frame, width=35)
        test_in.pack(side="left", padx=5)

        res_lbl = ttk.Label(test_frame, text="Result: ", font=("TkDefaultFont", 10, "bold"))
        res_lbl.pack(side="left", padx=10)

        def _on_test_change(*args):
            val = test_in.get()
            out = self.db.resolve_short_name(field_key, val)
            res_lbl.config(text=f"Result: {out}")

        test_in.bind("<KeyRelease>", _on_test_change)

    def _load_rules_for_field(self, field_key: str):
        tree = self.rule_trees[field_key]
        for row in tree.get_children():
            tree.delete(row)

        for r in self.db.get_rules(field_key):
            tree.insert(
                "",
                "end",
                iid=str(r.id),
                values=(
                    r.id,
                    r.priority,
                    r.pattern,
                    r.replacement,
                    "Yes" if r.is_regex else "No",
                    r.description,
                ),
            )

    def _add_rule(self, field_key: str):
        dialog = RuleDialog(self.root, field_name=field_key)
        self.root.wait_window(dialog)
        if dialog.result:
            self.db.add_rule(**dialog.result)
            self._load_rules_for_field(field_key)

    def _edit_rule(self, field_key: str):
        tree = self.rule_trees[field_key]
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("Selection", "Please select a rule to edit.", parent=self.root)
            return
        rule_id = int(sel[0])
        rule = [r for r in self.db.get_rules(field_key) if r.id == rule_id][0]
        dialog = RuleDialog(self.root, rule=rule, field_name=field_key)
        self.root.wait_window(dialog)
        if dialog.result:
            self.db.update_rule(rule_id=rule_id, **dialog.result)
            self._load_rules_for_field(field_key)

    def _delete_rule(self, field_key: str):
        tree = self.rule_trees[field_key]
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("Selection", "Please select a rule to delete.", parent=self.root)
            return
        rule_id = int(sel[0])
        if messagebox.askyesno(
            "Confirm", "Are you sure you want to delete this rule?", parent=self.root
        ):
            self.db.delete_rule(rule_id)
            self._load_rules_for_field(field_key)


def main():
    root = tk.Tk()
    _ = CourtCaseConfigApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
