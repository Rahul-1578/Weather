"""
Weather Forecast App - desktop (Tkinter) + terminal (CLI)
---------------------------------------------------------
Saara logic weather_core.py me hai; yahan sirf GUI aur CLI hai.

Run:
  python weather_app.py                              -> GUI
  python weather_app.py --cli Bhubaneswar            -> terminal
  python weather_app.py --here                       -> auto-detected location (IP se)
  python weather_app.py --compare Delhi Mumbai Pune  -> multi-city comparison
  (add --units imperial for °F / mph)
"""

import argparse
import sys
import threading

import weather_core as core
from weather_core import COMPARE_COLUMNS, THEMES, WeatherError

DEFAULT_CITY = "Bhubaneswar"  # location detect na ho aur history khali ho tab


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def print_report(report):
    u, c = report["units"], report["current"]
    print(f"\n{report['title']}")
    print("=" * len(report["title"]))
    if report.get("offline"):
        print(f"[OFFLINE] Internet nahi hai - {core.format_time(report['fetched_at'])} ka saved data.")
    print(f"{c['icon']}  {c['desc']}   (updated {c['updated']})")
    print(f"Temperature : {c['temp']}{u['temp']} (feels like {c['feels_like']}{u['temp']})")
    print(f"Humidity    : {c['humidity']}%")
    print(f"Wind        : {c['wind']} {u['wind']} {c['wind_dir']}")
    print(f"Pressure    : {c['pressure']} {u['pressure']}")
    print(f"Precip.     : {c['precip']} {u['precip']}")
    if report["uv"]:
        print(f"UV (max)    : {report['uv']['value']} - {report['uv']['label']}")
    aq = report["aqi"]
    if aq:
        print(f"Air quality : AQI {aq['aqi']} - {aq['label']}  "
              f"(PM2.5 {aq['pm2_5']}, PM10 {aq['pm10']} ug/m3)")
        print(f"              {aq['tip']}")
    else:
        print("Air quality : data available nahi")

    print("\nNext 24 hours (3-hour steps)")
    print("-" * 62)
    for h in report["hourly"][::3]:
        print(f"{h['label']}  {h['icon']}  {h['temp']:>5}{u['temp']}   rain {h['rain']}%")

    print("\n7-Day Forecast")
    print("-" * 62)
    for d in report["days"]:
        print(f"{d['date']:<10} {d['icon']} {d['desc']:<24} "
              f"{d['tmax']:>5}{u['temp']} / {d['tmin']:>5}{u['temp']}   rain {d['rain']}%  UV {d['uv']}")
    print()


def print_comparison(reports, errors):
    rows = core.comparison_rows(reports)
    widths = {col: max([len(col)] + [len(r[col]) for r in rows]) for col in COMPARE_COLUMNS}
    line = "  ".join(col.ljust(widths[col]) for col in COMPARE_COLUMNS)
    print("\n" + line)
    print("-" * len(line))
    for r in rows:
        print("  ".join(r[col].ljust(widths[col]) for col in COMPARE_COLUMNS))
    summary = core.comparison_summary(reports)
    if summary:
        print("\n" + summary)
    for name, message in errors:
        print(f"[!] {name}: {message}")
    print()


# --------------------------------------------------------------------------
# GUI (Tkinter)
# --------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import messagebox, ttk

    try:
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure
        has_mpl = True
    except ImportError:
        has_mpl = False

    data = core.load_data()
    state = {"place": None, "report": None, "compare": None, "theme": data["theme"]}

    root = tk.Tk()
    root.title("Weather Forecast App")
    root.geometry("1040x700")
    root.minsize(900, 620)
    root.columnconfigure(1, weight=1)
    root.rowconfigure(1, weight=1)

    city_var = tk.StringVar()
    unit_var = tk.StringVar(value=data["units"])
    status_var = tk.StringVar(value="City daalo aur Search dabao.")
    bold = ("Segoe UI", 11, "bold")

    # ---- top bar
    top = ttk.Frame(root, padding=12)
    top.grid(row=0, column=0, columnspan=2, sticky="ew")
    entry = ttk.Entry(top, textvariable=city_var, font=("Segoe UI", 12))
    entry.pack(side="left", fill="x", expand=True)
    search_btn = ttk.Button(top, text="Search")
    search_btn.pack(side="left", padx=(8, 0))
    here_btn = ttk.Button(top, text="📍 My location")
    here_btn.pack(side="left", padx=(8, 0))
    fav_btn = ttk.Button(top, text="☆ Save", width=9, state="disabled")
    fav_btn.pack(side="left", padx=(8, 0))
    ttk.Radiobutton(top, text="°C", variable=unit_var, value="metric").pack(side="left", padx=(14, 0))
    ttk.Radiobutton(top, text="°F", variable=unit_var, value="imperial").pack(side="left")
    theme_btn = ttk.Button(top, text="🌙 Dark", width=9)
    theme_btn.pack(side="left", padx=(14, 0))

    # ---- sidebar: favorites + history
    side = ttk.Frame(root, padding=(12, 0, 6, 8))
    side.grid(row=1, column=0, sticky="ns")
    ttk.Label(side, text="★ Favorites", font=bold).pack(anchor="w")
    fav_list = tk.Listbox(side, width=24, height=8, exportselection=False)
    fav_list.pack(fill="x")
    ttk.Button(side, text="Remove selected", command=lambda: remove_favorite()).pack(fill="x", pady=(3, 14))
    ttk.Label(side, text="🕘 Recent searches", font=bold).pack(anchor="w")
    hist_list = tk.Listbox(side, width=24, height=8, exportselection=False)
    hist_list.pack(fill="x")
    ttk.Button(side, text="Clear history", command=lambda: clear_history()).pack(fill="x", pady=(3, 0))

    # ---- tabs
    nb = ttk.Notebook(root)
    nb.grid(row=1, column=1, sticky="nsew", padx=(6, 12), pady=(0, 6))
    now_tab, hourly_tab = ttk.Frame(nb, padding=10), ttk.Frame(nb, padding=6)
    week_tab, cmp_tab = ttk.Frame(nb, padding=8), ttk.Frame(nb, padding=8)
    nb.add(now_tab, text="  Now  ")
    nb.add(hourly_tab, text="  Next 24 hours  ")
    nb.add(week_tab, text="  7-day forecast  ")
    nb.add(cmp_tab, text="  Compare  ")

    # Now tab
    offline_lbl = ttk.Label(now_tab, text="", style="Warn.TLabel")
    cur_frame = ttk.LabelFrame(now_tab, text="Current weather", padding=12)
    cur_frame.pack(fill="x")
    title_lbl = ttk.Label(cur_frame, text="—", font=("Segoe UI", 14, "bold"))
    title_lbl.grid(row=0, column=0, columnspan=2, sticky="w")
    big_lbl = ttk.Label(cur_frame, text="", font=("Segoe UI", 28))
    big_lbl.grid(row=1, column=0, rowspan=2, sticky="w", padx=(0, 24))
    desc_lbl = ttk.Label(cur_frame, text="", font=("Segoe UI", 12))
    desc_lbl.grid(row=1, column=1, sticky="w")
    details_lbl = ttk.Label(cur_frame, text="", justify="left")
    details_lbl.grid(row=2, column=1, sticky="w")

    air_frame = ttk.LabelFrame(now_tab, text="Air quality & UV", padding=12)
    air_frame.pack(fill="x", pady=(10, 0))
    aqi_badge = tk.Label(air_frame, text="—", font=("Segoe UI", 14, "bold"), padx=10, pady=3)
    aqi_badge.pack(anchor="w")
    aq_detail = ttk.Label(air_frame, text="", justify="left")
    aq_detail.pack(anchor="w", pady=(6, 8))
    uv_lbl = ttk.Label(air_frame, text="", justify="left")
    uv_lbl.pack(anchor="w")
    ttk.Label(now_tab, text="AQI = US AQI scale (Open-Meteo Air Quality API).",
              style="Muted.TLabel").pack(anchor="w", pady=(8, 0))

    # Hourly tab
    chart_summary = ttk.Label(hourly_tab, text="", font=("Segoe UI", 10, "bold"))
    chart_summary.pack(side="bottom", pady=(4, 0))
    if has_mpl:
        fig = Figure(figsize=(6.4, 3.8), dpi=100)
        canvas = FigureCanvasTkAgg(fig, master=hourly_tab)
        canvas.get_tk_widget().pack(fill="both", expand=True)
    else:
        ttk.Label(hourly_tab, text="Chart ke liye matplotlib install karo:\n\npip install matplotlib",
                  justify="center").pack(expand=True)

    # 7-day tab
    cols = ("date", "cond", "high", "low", "rain", "uv", "sun")
    tree = ttk.Treeview(week_tab, columns=cols, show="headings", height=8)
    for col, text, width in [("date", "Date", 90), ("cond", "Condition", 190), ("high", "High", 70),
                             ("low", "Low", 70), ("rain", "Rain %", 60), ("uv", "UV", 50),
                             ("sun", "Sunrise / Sunset", 130)]:
        tree.heading(col, text=text)
        tree.column(col, width=width, anchor="w" if col == "cond" else "center")
    tree.pack(fill="both", expand=True)

    # Compare tab
    cmp_var = tk.StringVar()
    cmp_bar = ttk.Frame(cmp_tab)
    cmp_bar.pack(fill="x")
    cmp_entry = ttk.Entry(cmp_bar, textvariable=cmp_var, font=("Segoe UI", 11))
    cmp_entry.pack(side="left", fill="x", expand=True)
    cmp_btn = ttk.Button(cmp_bar, text="Compare")
    cmp_btn.pack(side="left", padx=(8, 0))
    cmp_fav_btn = ttk.Button(cmp_bar, text="Use favorites")
    cmp_fav_btn.pack(side="left", padx=(8, 0))
    ttk.Label(cmp_tab, text=f"2-{core.MAX_COMPARE} cities, comma se alag karo. Jaise: Delhi, Mumbai, Kolkata",
              style="Muted.TLabel").pack(anchor="w", pady=(4, 6))
    cmp_tree = ttk.Treeview(cmp_tab, columns=COMPARE_COLUMNS, show="headings", height=5)
    for col, width in zip(COMPARE_COLUMNS, (120, 60, 70, 130, 65, 80, 70, 40, 120)):
        cmp_tree.heading(col, text=col)
        cmp_tree.column(col, width=width, minwidth=40, anchor="w" if col in ("City", "Condition", "AQI") else "center")
    cmp_tree.pack(fill="x")
    cmp_summary = ttk.Label(cmp_tab, text="", font=("Segoe UI", 10, "bold"))
    cmp_summary.pack(pady=(6, 0))
    if has_mpl:
        cmp_fig = Figure(figsize=(6.4, 3.2), dpi=100)
        cmp_canvas = FigureCanvasTkAgg(cmp_fig, master=cmp_tab)
        cmp_canvas.get_tk_widget().pack(fill="both", expand=True, pady=(6, 0))

    ttk.Label(root, textvariable=status_var, padding=(12, 0, 12, 8)).grid(row=2, column=0, columnspan=2, sticky="ew")

    # ---- theme
    def apply_theme():
        name = state["theme"]
        t = THEMES[name]
        style = ttk.Style(root)
        style.theme_use("clam")
        root.configure(bg=t["bg"])
        style.configure(".", background=t["bg"], foreground=t["fg"], bordercolor=t["border"],
                        lightcolor=t["bg"], darkcolor=t["bg"], troughcolor=t["card"])
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabel", background=t["bg"], foreground=t["fg"])
        style.configure("Muted.TLabel", foreground=t["muted"])
        style.configure("Warn.TLabel", foreground=t["warn"], font=bold)
        style.configure("TLabelframe", background=t["bg"], bordercolor=t["border"])
        style.configure("TLabelframe.Label", background=t["bg"], foreground=t["fg"], font=bold)
        style.configure("TButton", background=t["button"], foreground=t["fg"], bordercolor=t["border"],
                        focusthickness=0, padding=5)
        style.map("TButton", background=[("active", t["accent"]), ("disabled", t["bg"])],
                  foreground=[("active", t["accent_fg"]), ("disabled", t["muted"])])
        style.configure("TRadiobutton", background=t["bg"], foreground=t["fg"])
        style.map("TRadiobutton", background=[("active", t["bg"])])
        style.configure("TEntry", fieldbackground=t["card"], foreground=t["fg"], insertcolor=t["fg"])
        style.configure("TNotebook", background=t["bg"], bordercolor=t["border"])
        style.configure("TNotebook.Tab", background=t["button"], foreground=t["fg"], padding=(10, 4))
        style.map("TNotebook.Tab", background=[("selected", t["card"])], foreground=[("selected", t["fg"])])
        style.configure("Treeview", background=t["card"], fieldbackground=t["card"], foreground=t["fg"],
                        rowheight=26, bordercolor=t["border"])
        style.configure("Treeview.Heading", background=t["button"], foreground=t["fg"])
        style.map("Treeview", background=[("selected", t["accent"])], foreground=[("selected", t["accent_fg"])])
        for lb in (fav_list, hist_list):
            lb.config(bg=t["card"], fg=t["fg"], selectbackground=t["accent"], selectforeground=t["accent_fg"],
                      highlightthickness=0, relief="flat")
        theme_btn.config(text="☀️ Light" if name == "dark" else "🌙 Dark")
        render_air()
        redraw_charts()

    def toggle_theme():
        state["theme"] = "dark" if state["theme"] == "light" else "light"
        data["theme"] = state["theme"]
        core.save_data(data)
        apply_theme()

    def redraw_charts():
        if not has_mpl:
            return
        if state["report"]:
            core.draw_chart(fig, state["report"], state["theme"])
            canvas.draw_idle()
        if state["compare"]:
            core.draw_compare_chart(cmp_fig, state["compare"], state["theme"])
            cmp_canvas.draw_idle()

    # ---- rendering
    def render_air():
        t = THEMES[state["theme"]]
        report = state["report"]
        aq = report["aqi"] if report else None
        if aq:
            aqi_badge.config(text=f"AQI {aq['aqi']}  -  {aq['label']}", bg=aq["color"], fg=aq["text_color"])
            aq_detail.config(text=(f"PM2.5: {aq['pm2_5']}   PM10: {aq['pm10']}   "
                                   f"O₃: {aq['ozone']}   NO₂: {aq['no2']}   (µg/m³)\n{aq['tip']}"))
        else:
            aqi_badge.config(text="AQI data available nahi hai" if report else "—",
                             bg=t["button"], fg=t["fg"])
            aq_detail.config(text="")

    def set_offline(text):
        if text:
            offline_lbl.config(text=text)
            offline_lbl.pack(fill="x", pady=(0, 8), before=cur_frame)
        else:
            offline_lbl.pack_forget()

    def refresh_lists():
        for widget, key in ((fav_list, "favorites"), (hist_list, "history")):
            widget.delete(0, "end")
            for p in data[key]:
                widget.insert("end", core.place_short(p))

    def update_fav_btn():
        place = state["place"]
        if place is None:
            fav_btn.config(state="disabled", text="☆ Save")
        else:
            fav_btn.config(state="normal", text="★ Saved" if core.is_favorite(data, place) else "☆ Save")

    def show(report):
        u, c = report["units"], report["current"]
        place = report["place"]
        state["place"], state["report"] = place, report
        city_var.set(place["name"])

        title_lbl.config(text=report["title"])
        big_lbl.config(text=f"{c['icon']} {c['temp']}{u['temp']}")
        desc_lbl.config(text=f"{c['desc']}  (feels like {c['feels_like']}{u['temp']})")
        details_lbl.config(text=(
            f"Humidity: {c['humidity']}%    Wind: {c['wind']} {u['wind']} {c['wind_dir']}\n"
            f"Pressure: {c['pressure']} {u['pressure']}    Precipitation: {c['precip']} {u['precip']}"))
        render_air()
        uv = report["uv"]
        uv_lbl.config(text=(f"UV index (aaj ka max): {uv['value']}  -  {uv['label']}\n{uv['tip']}") if uv else "")

        redraw_charts()
        chart_summary.config(text=core.hourly_summary(report))

        tree.delete(*tree.get_children())
        for d in report["days"]:
            tree.insert("", "end", values=(
                d["date"], f"{d['icon']} {d['desc']}", f"{d['tmax']}{u['temp']}", f"{d['tmin']}{u['temp']}",
                f"{d['rain']}%", d["uv"], f"{d['sunrise']} / {d['sunset']}"))

        core.add_history(data, place)
        data["units"] = unit_var.get()
        core.save_data(data)
        refresh_lists()
        update_fav_btn()

        if report.get("offline"):
            set_offline(f"⚠ Offline mode: internet nahi hai, {core.format_time(report['fetched_at'])} "
                        "ka saved data dikha rahe hain.")
            status_var.set("Offline - saved data dikha rahe hain")
        else:
            set_offline("")
            status_var.set(f"Updated: {c['updated']}" + ("  (cache se)" if report.get("cached") else ""))

    def show_compare(result):
        reports, errors = result
        state["compare"] = reports
        cmp_tree.delete(*cmp_tree.get_children())
        for row in core.comparison_rows(reports):
            cmp_tree.insert("", "end", values=[row[col] for col in COMPARE_COLUMNS])
        cmp_summary.config(text=core.comparison_summary(reports))
        redraw_charts()
        if errors:
            status_var.set("Ye cities nahi mili: " + ", ".join(name for name, _ in errors))
        else:
            status_var.set(f"{len(reports)} cities compare ho gayi.")

    # ---- background work
    def set_busy(busy):
        st = "disabled" if busy else "normal"
        for b in (search_btn, here_btn, cmp_btn):
            b.config(state=st)

    latest = {}  # newest request number per kind: an older, slower result must not overwrite a newer one

    def run_async(task, on_ok, kind="weather"):
        latest[kind] = mine = latest.get(kind, 0) + 1
        set_busy(True)
        status_var.set("Loading...")

        def finish(fn):
            if latest[kind] != mine:
                return  # a newer request replaced this one
            set_busy(False)
            fn()

        def fail(message, popup):
            status_var.set(message)
            if popup:
                messagebox.showwarning("Weather", message)

        def worker():
            try:
                result = task()
            except WeatherError as err:
                root.after(0, lambda m=str(err): finish(lambda: fail(m, True)))
            except Exception as err:  # unexpected
                root.after(0, lambda m=f"Kuch galat ho gaya: {err}": finish(lambda: fail(m, False)))
            else:
                root.after(0, lambda: finish(lambda: on_ok(result)))

        threading.Thread(target=worker, daemon=True).start()

    # ---- actions
    def search(_event=None):
        city, units = city_var.get(), unit_var.get()
        run_async(lambda: core.get_report(city, units, force=True), show)

    def load_place(place, force=False):
        units = unit_var.get()
        run_async(lambda: core.get_report_for_place(place, units, force=force), show)

    def locate():
        units = unit_var.get()

        def task():
            place = core.detect_location()
            return core.get_report_for_place(place, units, force=True)

        run_async(task, show)

    def ask_location():
        if messagebox.askyesno("Location", "Apni location ka weather dikhayein?\n\n"
                               "(Aapke IP address se approximate city nikali jayegi.)"):
            locate()

    def compare(_event=None, names=None):
        names = names or [n.strip() for n in cmp_var.get().split(",") if n.strip()]
        units = unit_var.get()

        def done(result):
            state["compare_names"] = names  # unit badalne par yahi cities dobara compare hongi
            show_compare(result)

        run_async(lambda: core.compare_cities(names, units, force=True), done, "compare")

    def use_favorites():
        cmp_var.set(", ".join(p["name"] for p in data["favorites"][:core.MAX_COMPARE]))

    def toggle_fav():
        if state["place"] is None:
            return
        core.toggle_favorite(data, state["place"])
        core.save_data(data)
        refresh_lists()
        update_fav_btn()

    def remove_favorite():
        sel = fav_list.curselection()
        if sel:
            del data["favorites"][sel[0]]
            core.save_data(data)
            refresh_lists()
            update_fav_btn()

    def clear_history():
        data["history"].clear()
        core.save_data(data)
        refresh_lists()

    def on_pick(widget, key):
        sel = widget.curselection()
        if sel:
            load_place(data[key][sel[0]])

    def on_units_changed(*_):
        if state["place"] is not None:
            load_place(state["place"])
        if state["compare"] and state.get("compare_names"):
            compare(names=state["compare_names"])

    search_btn.config(command=search)
    here_btn.config(command=locate)
    fav_btn.config(command=toggle_fav)
    theme_btn.config(command=toggle_theme)
    cmp_btn.config(command=compare)
    cmp_fav_btn.config(command=use_favorites)
    entry.bind("<Return>", search)
    cmp_entry.bind("<Return>", compare)
    fav_list.bind("<<ListboxSelect>>", lambda e: on_pick(fav_list, "favorites"))
    hist_list.bind("<<ListboxSelect>>", lambda e: on_pick(hist_list, "history"))
    unit_var.trace_add("write", on_units_changed)

    apply_theme()
    refresh_lists()
    entry.focus()
    if data["history"]:
        load_place(data["history"][0])  # last viewed city
    else:
        city_var.set(DEFAULT_CITY)
        search()
    root.after(400, ask_location)  # app khulte hi location ka popup
    root.mainloop()


# --------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Weather Forecast App (Open-Meteo)")
    parser.add_argument("--cli", metavar="CITY", help="GUI ki jagah terminal me weather dikhao")
    parser.add_argument("--here", action="store_true", help="terminal me apni (IP se detect hui) location ka weather")
    parser.add_argument("--compare", metavar="CITY", nargs="+", help="2-5 cities compare karo")
    parser.add_argument("--units", choices=["metric", "imperial"], default="metric")
    args = parser.parse_args()

    try:
        if args.compare:
            names = [n.strip() for arg in args.compare for n in arg.split(",") if n.strip()]
            reports, errors = core.compare_cities(names, args.units)
            print_comparison(reports, errors)
        elif args.cli or args.here:
            if args.here:
                report = core.get_report_for_place(core.detect_location(), args.units)
            else:
                report = core.get_report(args.cli, args.units)
            print_report(report)
            data = core.load_data()
            core.add_history(data, report["place"])
            core.save_data(data)
        else:
            run_gui()
    except WeatherError as err:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
