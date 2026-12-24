// The plan-usage meter, drawn by the app: next to the tab bar, and a dialog on click.
//
// `plan_usage.py` owns the data (logins, fetches, the cache, the text). This view only
// asks it twice: `bar` for the one line, `json` for every window of every provider.
// No terminal and no `hc` terminal is involved, so nothing has to be kept alive: the
// Herdr app is the surface, and the same numbers are on https://ssh-pi.haiho.net/usage/
// for when the window is closed.
//
// In a layout block (no `props().overlay`): one line, `GPT 12/2 4h28m · DS $6.43`.
// `"props": { "fit": "<block id>" }` keeps that block exactly as wide as the line.
// Opened with `mod.open`: the popup's own detail. `r` refreshes, `q` or Esc closes.
import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { exec, props, theme, run, window, closeOverlay, checking, home, settings, readTextFile } from "herdr";

const DIRS = ["F:\\Dev\\herdr-plan-usage", `${home()}\\dev\\herdr-plan-usage`];
// `py` is the launcher Windows ships; the others are what PATH usually holds. The one
// that answers first is remembered, so a machine without `python` on PATH costs one miss.
const PYTHONS = ["python", "py", "python3"];
const SEP = home().includes("\\") ? "\\" : "/";
const SEVERITY = { green: "ansi2", yellow: "ansi3", red: "ansi1" };
const lastLine = (text) =>
  (text ?? "").split("\n").map((s) => s.trim()).filter(Boolean).pop() ?? "";

export default class PlanUsage extends View {
  init(_props, cx) {
    const p = props();
    this.dir = null;
    this.python = null;
    this.busy = false;
    if (p?.overlay) {
      this.data = null;
      this.error = null;
      this.handle = cx.focus_handle();
      this.handle.focus();
      this.load(cx, false);
      // `json` re-reads the cache and fetches at most every 2 minutes, so a 30 s
      // repaint only keeps "updated … ago" honest.
      cx.timer.every(30000, (cx) => this.load(cx, false));
    } else {
      this.line = "";
      this.fitBlock = p?.fit ?? null;
      this.fitted = 0;
      this.refresh(cx);
      // `bar` keeps its own floor per provider: asking once a minute is one cache read.
      cx.timer.every(60000, (cx) => this.refresh(cx));
    }
  }

  // Absolute paths with the host's own separator, so the same file works on both.
  async script() {
    if (this.dir) return this.dir;
    for (const dir of DIRS) {
      const found = await readTextFile(`${dir}${SEP}plan_usage.py`).catch(() => null);
      if (found) return (this.dir = dir);
    }
    return null;
  }

  async call(args) {
    const dir = await this.script();
    if (!dir) return null;
    for (const python of this.python ? [this.python] : PYTHONS) {
      try {
        const r = await exec(python, [`${dir}${SEP}plan_usage.py`, ...args], { cwd: dir, timeout: 120000 });
        if (r.code === 0) return (this.python = python), r.stdout;
      } catch {
        // not on PATH under that name, or it cannot run the script
      }
    }
    return null;
  }

  // ── the line beside the tabs ───────────────────────────────────────

  refresh(cx) {
    if (this.busy || checking() || window()?.visible === false) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      try {
        const line = lastLine(await this.call(["bar"]));
        if (line && line !== this.line) {
          this.line = line;
          cx.notify();
        }
      } finally {
        this.busy = false;
      }
    });
  }

  // Layout sizes are px at zoom 1; measured sizes are window px.
  fit(width) {
    if (!this.fitBlock || checking() || !(width > 0)) return;
    const px = Math.ceil(width / (settings().zoom || 1)) + 24; // + the bar's own padding
    if (Math.abs(px - this.fitted) < 2) return;
    this.fitted = px;
    run("layout.resize", { id: this.fitBlock, px });
  }

  bar() {
    const t = theme();
    return h_flex().size_full().min_w(0).px(12).items_center().justify_end().overflow_hidden()
      .bg(t.chrome).border_b(1).border_color(t.border)
      .child(h_flex().id("plan-usage-line").h(28).px(10).flex_none().items_center().rounded(7).cursor_pointer()
        .whitespace_nowrap().text_size(12.5).text_color(t.muted)
        .hover((s) => s.bg(t.hover).text_color(t.foreground))
        .tooltip("Plan usage: click for every window")
        .on_size_change((size) => this.fit(size.width))
        // The block is a window drag handle: a press here clicks instead of dragging.
        .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
        .on_click(() => run("mod.open", { name: "plan-usage" }))
        .child(this.line || "Plan usage"));
  }

  // ── the dialog ─────────────────────────────────────────────────────

  load(cx, now) {
    if (this.busy || checking()) return;
    this.busy = true;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const out = await this.call(now ? ["json", "now"] : ["json"]);
        if (!out) throw new Error("plan_usage.py not found");
        this.data = JSON.parse(out);
        this.error = null;
      } catch (e) {
        this.error = String(e);
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
  }

  window(w, t) {
    const used = typeof w.used === "number" ? w.used : null;
    const colour = t[SEVERITY[w.severity]] ?? t.border;
    return h_flex().h(22).pl(18).gap(12).items_center()
      .child(div().w(132).flex_none().truncate().text_color(t.muted).child(w.label))
      .child(div().flex_1().min_w(0).h(5).rounded(3).bg(t.border)
        .child(div().h(5).rounded(3).bg(colour)
          .w(`${used === null ? 0 : Math.max(used > 0 ? 1 : 0, Math.min(100, used))}%`)))
      .child(div().w(44).flex_none().text_right().text_color(t.foreground)
        .child(used === null ? (w.amount || "–") : `${used}%`))
      .child(div().w(160).flex_none().truncate().text_color(t.dim).child(w.reset));
  }

  account(a, t) {
    return v_flex().gap(6)
      .child(h_flex().gap(10).items_center()
        .child(div().size(7).rounded(4).bg(t[a.color] ?? t.accent))
        .child(div().font_semibold().text_color(t.foreground).child(a.name))
        .child(div().text_color(t.dim).child(a.plan))
        .child(div().text_color(t.dim).child(a.account)))
      .children(a.windows.map((w) => this.window(w, t)))
      .when(a.windows.length === 0, (el) => el.child(div().pl(18).text_color(t.dim).child(this.busy ? "Loading…" : "–")))
      .when(Boolean(a.error), (el) => el.child(div().pl(18).text_color(t.ansi1)
        .child(`⚠ ${a.error}${a.updated ? ` · value from ${a.updated}` : ""}`)))
      .when(!a.error && Boolean(a.updated), (el) => el.child(div().pl(18).text_color(t.dim).child(`updated ${a.updated}`)));
  }

  panel(cx) {
    const t = theme();
    const close = () => closeOverlay(props().overlay);
    return v_flex().id("plan-usage").track_focus(this.handle)
      .on_key_down((e) => {
        if (e.key === "escape" || e.key === "q") close();
        else if (e.key === "r") this.load(cx, true);
      })
      .w_full().p(18).gap(16).bg(t.popover).text_size(12.5)
      .child(h_flex().h(22).items_center().justify_between()
        .child(div().text_size(15).font_semibold().text_color(t.foreground).child("Plan usage"))
        .child(div().px(6).py(2).rounded(5).text_size(11).text_color(t.dim).cursor_pointer()
          .hover((s) => s.bg(t.hover).text_color(t.foreground)).on_click(close).child("Esc")))
      .children((this.data?.accounts ?? []).map((a) => this.account(a, t)))
      .when(!this.data && !this.error, (el) => el.child(div().text_color(t.dim).child("Loading…")))
      .when(Boolean(this.error), (el) => el.child(div().text_color(t.ansi1).child(this.error)))
      .child(h_flex().items_center().gap(6).text_size(11.5).text_color(t.dim)
        .child(div().px(6).py(2).rounded(5).cursor_pointer()
          .hover((s) => s.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.load(cx, true)).child("r refresh"))
        .child("· q close")
        .when(Boolean(this.data?.updated), (el) => el.child(`· updated ${this.data.updated}`))
        .when(this.busy, (el) => el.child("· refreshing…")));
  }

  render(cx) {
    return props()?.overlay ? this.panel(cx) : this.bar();
  }
}
