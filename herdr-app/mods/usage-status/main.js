import { View, div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { spaces, agents, theme, run, window, keys, exec, nextCommand, terminals, readTextFile, home } from "herdr";

// The plan-usage line herdr's tab bar used to carry, in the status bar instead:
// the app has no tab-bar plugin surface, and its tabs mod only follows the live
// title of an *agent* terminal, so a terminal title cannot carry the line here
// (`herdr-app/README` explains the layout clone that mounts this mod).
// `plan_usage.py bar` keeps its own 5-minute floor per provider, so asking it
// once a minute is one cheap read of its cache.
const DIRS = ["F:\\Dev\\herdr-plan-usage", `${home()}\\dev\\herdr-plan-usage`];
const PYTHONS = ["python", "python3"];

const lastLine = (text) =>
  (text ?? "").split("\n").map((s) => s.trim()).filter(Boolean).pop() ?? "";

// `terminal.peek` takes an address, not a name, and the usage terminal's address
// changes when it is restarted: resolve it every time instead of hardcoding one.
const usageAddress = () =>
  (terminals() ?? []).find((t) => t.name === "usage" && t.state === "live" && !String(t.address).includes("/"))?.address ?? null;

export default class UsageStatus extends View {
  init(_props, cx) {
    this.line = "";
    this.dir = null;
    this.busy = false;
    this.refresh(cx);
    cx.timer.every(60000, (cx) => this.refresh(cx));
    cx.spawn(async (cx) => {
      for (;;) {
        const command = await nextCommand();
        if (command === "panel") this.panel();
        else if (command === "refresh") this.force(cx);
      }
    });
  }

  // The live `usage` terminal, whose body is the panel's detail: what the old
  // `prefix+u` popup showed, including the per-window bars. The interactive
  // panel itself (s setup, r refresh) stays `plan_usage.py panel` in any shell —
  // a tab started from here would outlive the program and leave a shell behind.
  panel() {
    const address = usageAddress();
    if (address) run("terminal.peek", { terminal: address });
  }

  async script() {
    for (const dir of this.dir ? [this.dir] : DIRS) {
      const found = await readTextFile(`${dir}\\plan_usage.py`).catch(() => null);
      if (found) return (this.dir = dir), dir;
    }
    return null;
  }

  async read() {
    const dir = await this.script();
    if (!dir) return null;
    for (const python of PYTHONS) {
      let r;
      try {
        r = await exec(python, [`${dir}\\plan_usage.py`, "bar"], { cwd: dir, timeout: 120000 });
      } catch {
        continue; // not on PATH under that name
      }
      if (r.code === 0) {
        this.python = python;
        return lastLine(r.stdout) || null;
      }
    }
    return null;
  }

  refresh(cx) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      try {
        const line = await this.read();
        if (line && line !== this.line) {
          this.line = line;
          cx.notify();
        }
      } finally {
        this.busy = false;
      }
    });
  }

  // `bar` only reads the cache (`BAR_MAX_AGE`), so a click would look dead until
  // the next provider window. `refresh` re-asks every provider now under its own
  // 30 s floor and prints the fresh line, which is what the arrow repaints.
  async refreshNow() {
    const dir = await this.script();
    if (!dir) return null;
    for (const python of this.python ? [this.python] : PYTHONS) {
      let r;
      try {
        r = await exec(python, [`${dir}\\plan_usage.py`, "refresh"], { cwd: dir, timeout: 120000 });
      } catch {
        continue;
      }
      if (r.code === 0) {
        this.python = python;
        return lastLine(r.stdout) || null;
      }
    }
    return null;
  }

  // Repaint even when the text did not change: a click that shows nothing reads
  // as a button that does not work.
  force(cx) {
    if (this.busy) return;
    this.busy = true;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const line = await this.refreshNow();
        if (line) this.line = line;
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
  }

  // The palette key as actually bound, not a hardcoded one; without a
  // binding the hint stays useful ("commands") instead of lying.
  hint(t) {
    const mac = window()?.platform === "macos";
    const mod = { cmd: mac ? "⌘" : "Ctrl+", ctrl: mac ? "⌃" : "Ctrl+", shift: mac ? "⇧" : "Shift+", alt: mac ? "⌥" : "Alt+", option: mac ? "⌥" : "Alt+" };
    const b = keys().find((k) => k.section === "global" && k.action === "app.palette");
    const parts = b && b.keys.endsWith("--") ? [...b.keys.slice(0, -2).split("-"), "-"] : b?.keys.split("-");
    const key = parts && parts.map((p) => mod[p.toLowerCase()] ?? p.toUpperCase()).join("");
    return key ? `${key}  commands` : "commands";
  }

  render(cx) {
    const t = theme();
    const space = spaces().find(s => s.active);
    const list = agents();
    const needs = list.filter(a => a.status === "blocked").length;
    const label = (icon, text) => h_flex().gap(6).items_center().child(svg(`mods/workspace-chrome/${icon}.svg`).size(13)).child(text);
    return h_flex().size_full().px(14).gap(16).items_center().bg(t.chrome).border_t(1).border_color(t.border).text_size(11.8).text_color(t.muted)
      .child(label(space?.machine ? "server" : "monitor", space?.machine ?? "This computer"))
      .when(Boolean(space?.branch), el => el.child(label("branch", space.branch)))
      .child(h_flex().gap(6).items_center().child(div().size(6).rounded(3).bg(t.dim)).child(`${list.length} ${list.length === 1 ? "agent" : "agents"}`)
        .when(needs > 0, el => el.child(div().text_color(t.blocked).child(`· ${needs} ${needs === 1 ? "needs" : "need"} you`))))
      .child(div().flex_1())
      .when(Boolean(this.line), el => el.child(h_flex().gap(6).items_center()
        .child(div().id("usage").whitespace_nowrap().text_color(t.foreground).cursor_pointer()
          .on_click(() => this.panel())
          .child(this.line))
        .child(div().id("refresh").cursor_pointer().text_color(this.busy ? t.dim : t.muted)
          .on_click((_event, cx) => this.force(cx))
          .child(svg(this.busy ? "mods/workspace-chrome/spinner.svg" : "mods/usage-status/refresh.svg").size(12)))))
      .child(div().id("palette").text_color(t.dim).on_click(() => run("app.palette")).child(this.hint(t)));
  }
}
