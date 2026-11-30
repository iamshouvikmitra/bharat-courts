"""Cross-platform Tkinter desktop application to manage court case rules and settings."""

from __future__ import annotations

import asyncio
import base64
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk
from typing import Any

from bharat_courts import DistrictCourtClient
from bharat_courts.captcha.base import CaptchaSolver
from bharat_courts.districtcourts.config_db import CourtCaseConfigDB, FieldRule
from bharat_courts.districtcourts.parser import CaptchaError, parse_complex_value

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



class AddCourtDialog(tk.Toplevel):
    """Modal dialog to add a court using live cascading dropdowns."""

    def __init__(self, parent, db: CourtCaseConfigDB):
        super().__init__(parent)
        self.title("Add Target Court")
        self.geometry("520x340")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.db = db
        self.client = DistrictCourtClient()
        self.states_map: dict[str, str] = {}
        self.districts_map: dict[str, str] = {}
        self.complexes_map: dict[str, str] = {}

        frame = ttk.Frame(self, padding="15")
        frame.pack(fill="both", expand=True)

        # 1. State
        ttk.Label(frame, text="1. Select State:").grid(row=0, column=0, sticky="w", pady=4)
        self.state_var = tk.StringVar()
        self.state_combo = ttk.Combobox(
            frame, textvariable=self.state_var, state="readonly", width=42
        )
        self.state_combo.grid(row=0, column=1, pady=4)
        self.state_combo.bind("<<ComboboxSelected>>", self._on_state_selected)

        # 2. District
        ttk.Label(frame, text="2. Select District:").grid(row=1, column=0, sticky="w", pady=4)
        self.dist_var = tk.StringVar()
        self.dist_combo = ttk.Combobox(
            frame, textvariable=self.dist_var, state="disabled", width=42
        )
        self.dist_combo.grid(row=1, column=1, pady=4)
        self.dist_combo.bind("<<ComboboxSelected>>", self._on_district_selected)

        # 3. Court Complex
        ttk.Label(frame, text="3. Select Court Complex:").grid(row=2, column=0, sticky="w", pady=4)
        self.comp_var = tk.StringVar()
        self.comp_combo = ttk.Combobox(
            frame, textvariable=self.comp_var, state="disabled", width=42
        )
        self.comp_combo.grid(row=2, column=1, pady=4)
        self.comp_combo.bind("<<ComboboxSelected>>", self._on_complex_selected)

        # 4. Short Code
        ttk.Label(frame, text="4. Short Code (Tag):").grid(row=3, column=0, sticky="w", pady=4)
        self.short_name_var = tk.StringVar()
        self.short_entry = ttk.Entry(frame, textvariable=self.short_name_var, width=20)
        self.short_entry.grid(row=3, column=1, sticky="w", pady=4)

        # Status feedback label
        self.status_lbl = ttk.Label(
            frame, text="Loading states from eCourts...", font=("TkDefaultFont", 9, "italic")
        )
        self.status_lbl.grid(row=4, column=0, columnspan=2, sticky="w", pady=10)

        # Buttons
        btn_box = ttk.Frame(frame)
        btn_box.grid(row=5, column=0, columnspan=2, pady=10)
        self.save_btn = ttk.Button(
            btn_box, text="Add Court", command=self._on_save, state="disabled"
        )
        self.save_btn.pack(side="left", padx=5)
        ttk.Button(btn_box, text="Cancel", command=self.destroy).pack(side="left", padx=5)

        # Fetch states in background thread
        threading.Thread(target=self._fetch_states, daemon=True).start()

    def _fetch_states(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            states = loop.run_until_complete(self.client.list_states())
            loop.close()
            self.states_map = {name: code for code, name in states.items()}
            sorted_names = sorted(self.states_map.keys())
            self.after(0, lambda: self._update_states(sorted_names))
        except Exception as ex:
            self.after(0, lambda e=ex: self.status_lbl.config(text=f"Error loading states: {e}"))

    def _update_states(self, names: list[str]) -> None:
        self.state_combo["values"] = names
        self.status_lbl.config(text="Select a state to load districts.")

    def _on_state_selected(self, event=None) -> None:
        state_name = self.state_var.get()
        state_code = self.states_map.get(state_name)
        if not state_code:
            return

        self.dist_combo.set("")
        self.dist_combo["values"] = []
        self.dist_combo["state"] = "disabled"
        self.comp_combo.set("")
        self.comp_combo["values"] = []
        self.comp_combo["state"] = "disabled"
        self.save_btn["state"] = "disabled"
        self.status_lbl.config(text=f"Loading districts for {state_name}...")

        threading.Thread(target=self._fetch_districts, args=(state_code,), daemon=True).start()

    def _fetch_districts(self, state_code: str) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            districts = loop.run_until_complete(self.client.list_districts(state_code))
            loop.close()
            self.districts_map = {name: code for code, name in districts.items()}
            sorted_names = sorted(self.districts_map.keys())
            self.after(0, lambda: self._update_districts(sorted_names))
        except Exception as ex:
            self.after(0, lambda e=ex: self.status_lbl.config(text=f"Error loading districts: {e}"))

    def _update_districts(self, names: list[str]) -> None:
        self.dist_combo["values"] = names
        self.dist_combo["state"] = "readonly"
        self.status_lbl.config(text="Select a district to load court complexes.")

    def _on_district_selected(self, event=None) -> None:
        state_name = self.state_var.get()
        state_code = self.states_map.get(state_name)
        dist_name = self.dist_var.get()
        dist_code = self.districts_map.get(dist_name)
        if not state_code or not dist_code:
            return

        self.comp_combo.set("")
        self.comp_combo["values"] = []
        self.comp_combo["state"] = "disabled"
        self.save_btn["state"] = "disabled"
        self.status_lbl.config(text=f"Loading complexes for {dist_name}...")

        threading.Thread(
            target=self._fetch_complexes, args=(state_code, dist_code), daemon=True
        ).start()

    def _fetch_complexes(self, state_code: str, dist_code: str) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            complexes = loop.run_until_complete(self.client.list_complexes(state_code, dist_code))
            loop.close()
            self.complexes_map = {name: raw_val for raw_val, name in complexes.items()}
            sorted_names = sorted(self.complexes_map.keys())
            self.after(0, lambda: self._update_complexes(sorted_names))
        except Exception as ex:
            self.after(0, lambda e=ex: self.status_lbl.config(text=f"Error loading complexes: {e}"))


    def _update_complexes(self, names: list[str]) -> None:
        self.comp_combo["values"] = names
        self.comp_combo["state"] = "readonly"
        self.status_lbl.config(text="Select a court complex.")

    def _on_complex_selected(self, event=None) -> None:
        comp_name = self.comp_var.get()
        if not comp_name:
            return

        if not self.short_name_var.get().strip():
            words = [w for w in comp_name.replace(",", " ").split() if w]
            initials = "".join([w[0].upper() for w in words[:4]])
            self.short_name_var.set(initials or "COURT")

        self.save_btn["state"] = "normal"
        self.status_lbl.config(text="Ready to add court.")

    def _on_save(self) -> None:
        state_name = self.state_var.get().strip()
        state_code = self.states_map.get(state_name, "")
        dist_name = self.dist_var.get().strip()
        dist_code = self.districts_map.get(dist_name, "")
        comp_name = self.comp_var.get().strip()
        raw_val = self.complexes_map.get(comp_name, "")
        short_name = self.short_name_var.get().strip()

        if not (state_code and dist_code and raw_val and short_name):
            messagebox.showerror(
                "Validation",
                "Please select State, District, Complex and enter a Short Code.",
                parent=self,
            )
            return

        complex_code, est_codes, needs_est = parse_complex_value(raw_val)

        self.db.add_target(
            state_name=state_name,
            state_code=state_code,
            dist_name=dist_name,
            dist_code=dist_code,
            complex_name=comp_name,
            complex_code=complex_code,
            short_name=short_name,
            est_codes=",".join(est_codes),
            needs_est=needs_est,
            is_active=True,
        )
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

        # Target Courts Tab
        self._build_target_courts_tab()

        # Settings Tab
        self._build_settings_tab()

        # Rules Tabs for each field
        self.rule_trees: dict[str, ttk.Treeview] = {}
        for field_key, field_label in FIELDS:
            self._build_field_rules_tab(field_key, field_label)

    def _build_target_courts_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(tab, text="🏛️ Target Courts")

        btn_bar = ttk.Frame(tab)
        btn_bar.pack(fill="x", pady=(0, 5))
        ttk.Button(btn_bar, text="Add Court", command=self._add_court).pack(side="left", padx=2)
        ttk.Button(btn_bar, text="Edit Short Code", command=self._edit_court).pack(
            side="left", padx=2
        )
        ttk.Button(btn_bar, text="Delete Court", command=self._delete_court).pack(
            side="left", padx=2
        )
        ttk.Button(btn_bar, text="Reset to Defaults", command=self._reset_courts).pack(
            side="left", padx=2
        )

        ttk.Label(
            tab,
            text="Tip: Double-click row or press Space to toggle Active status for batch scanning.",
            font=("TkDefaultFont", 9, "italic"),
        ).pack(anchor="w", pady=(2, 4))

        cols = ("id", "active", "short_name", "state", "district", "complex")
        self.targets_tree = ttk.Treeview(tab, columns=cols, show="headings", height=14)
        self.targets_tree.heading("id", text="ID")
        self.targets_tree.heading("active", text="Active")
        self.targets_tree.heading("short_name", text="Short Code")
        self.targets_tree.heading("state", text="State")
        self.targets_tree.heading("district", text="District")
        self.targets_tree.heading("complex", text="Court Complex")

        self.targets_tree.column("id", width=40, anchor="center")
        self.targets_tree.column("active", width=60, anchor="center")
        self.targets_tree.column("short_name", width=100, anchor="w")
        self.targets_tree.column("state", width=120, anchor="w")
        self.targets_tree.column("district", width=160, anchor="w")
        self.targets_tree.column("complex", width=260, anchor="w")

        self.targets_tree.pack(fill="both", expand=True)

        self.targets_tree.bind("<Double-1>", lambda e: self._toggle_court_active())
        self.targets_tree.bind("<space>", lambda e: self._toggle_court_active())

        self._load_target_courts()

    def _load_target_courts(self) -> None:
        for row in self.targets_tree.get_children():
            self.targets_tree.delete(row)
        for t in self.db.get_targets():
            self.targets_tree.insert(
                "",
                "end",
                iid=str(t.id),
                values=(
                    t.id,
                    "☑ Yes" if t.is_active else "☐ No",
                    t.short_name,
                    t.state_name,
                    t.dist_name,
                    t.complex_name,
                ),
            )

    def _toggle_court_active(self) -> None:
        sel = self.targets_tree.selection()
        if not sel:
            return
        target_id = int(sel[0])
        self.db.toggle_target_active(target_id)
        self._load_target_courts()
        if self.targets_tree.exists(str(target_id)):
            self.targets_tree.selection_set(str(target_id))

    def _add_court(self) -> None:
        dialog = AddCourtDialog(self.root, db=self.db)
        self.root.wait_window(dialog)
        self._load_target_courts()

    def _edit_court(self) -> None:
        sel = self.targets_tree.selection()
        if not sel:
            messagebox.showwarning("Selection", "Please select a court to edit.", parent=self.root)
            return
        target_id = int(sel[0])
        matching = [t for t in self.db.get_targets() if t.id == target_id]
        if not matching:
            return
        target = matching[0]

        win = tk.Toplevel(self.root)
        win.title("Edit Short Code")
        win.geometry("340x140")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        f = ttk.Frame(win, padding="15")
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Edit Short Code for:\n{target.complex_name}").pack(anchor="w")
        val_var = tk.StringVar(value=target.short_name)
        ent = ttk.Entry(f, textvariable=val_var, width=25)
        ent.pack(pady=6)
        ent.focus_set()

        def _save() -> None:
            new_val = val_var.get().strip()
            if new_val:
                self.db.update_target(target_id, short_name=new_val)
                self._load_target_courts()
                win.destroy()

        ent.bind("<Return>", lambda e: _save())
        ttk.Button(f, text="Save", command=_save).pack(pady=4)

    def _delete_court(self) -> None:
        sel = self.targets_tree.selection()
        if not sel:
            messagebox.showwarning(
                "Selection", "Please select a court to delete.", parent=self.root
            )
            return
        target_id = int(sel[0])
        if messagebox.askyesno(
            "Confirm", "Are you sure you want to delete this target court?", parent=self.root
        ):
            self.db.delete_target(target_id)
            self._load_target_courts()

    def _reset_courts(self) -> None:
        if messagebox.askyesno(
            "Reset", "Reset court targets to the 13 default courts?", parent=self.root
        ):
            self.db.reset_targets_to_defaults()
            self._load_target_courts()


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
