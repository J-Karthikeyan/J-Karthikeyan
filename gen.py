#!/usr/bin/env python3
import base64, io, json, logging, os, subprocess, sys
from fontTools import subset
from fontTools.ttLib import TTFont

logging.getLogger("fontTools.subset").setLevel(logging.ERROR)  # Nerd Font PfEd table noise

LOGIN = "J-Karthikeyan"
EXCLUDE = set(filter(None, os.environ.get("PROFILE_EXCLUDE", "").split(",")))
FONTS = {
    False: os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "JetBrainsMonoNerdFont-Regular.ttf"),
    True: os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "JetBrainsMonoNerdFont-Bold.ttf"),
}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

BG, BG1, FG = "#14100F", "#241F1C", "#E6CC98"
ORANGE, RED, OLIVE, SAGE, SAND = "#DA7638", "#D18263", "#929457", "#77936C", "#D8B273"
MUTED, DIM, BORDER, BAND = "#4F4B3C", "#7D7761", "#38332C", "#814826"
ANSI = ["#1b1715", "#d18263", "#929457", "#e6cc98", "#77936c", "#da7638", "#80885f", "#e6cc98",
        "#4f4b3c", "#d18263", "#d8b273", "#d8b273", "#80885f", "#da7638", "#77936c", "#7d7761"]

FS, CW, LH = 14, 8.4, 21  # font size, cell width (0.6em), line height
COLS = 96
PAD = 22
W = round(COLS * CW + 2 * PAD)
TMUX = "\uebc8"
CELL_H = FS * 1.32 * 1.05
BASE = FS * 1.02 + (CELL_H - FS * 1.32) / 2
ROUND_L, ROUND_R = "\ue0b6", "\ue0b4"
TEXT_CSS = f"text{{font-family:jbm,ui-monospace,Menlo,monospace;font-size:{FS}px}}"
SITE_ROWS = 18

def gh(*args):
    return json.loads(subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout)


def prs():
    """→ (merged PR count, public PRs newest first, stars per public repo, repo count).
    The private part is live when gh can see those repos (your login), else PROFILE_PRIVATE_PRS /
    PROFILE_PRIVATE_REPOS: CI's token only sees public repos. `gen.py --private-counts` prints them."""
    merged = gh("search", "prs", "--author", LOGIN, "--merged", "--limit", "500",
                "--json", "repository,title,closedAt,url")
    merged = [p for p in merged if p["repository"]["nameWithOwner"] not in EXCLUDE]
    private = {}
    for p in merged:
        repo = p["repository"]["nameWithOwner"]
        if repo not in private:
            private[repo] = gh("api", f"repos/{repo}")["private"]
    public = [p for p in merged if not private[p["repository"]["nameWithOwner"]]]
    public.sort(key=lambda p: p["closedAt"], reverse=True)
    stars = {r: gh("api", f"repos/{r}")["stargazers_count"] for r in {p["repository"]["nameWithOwner"] for p in public}}
    hidden_prs, hidden_repos = len(merged) - len(public), sum(private.values())
    if os.environ.get("PROFILE_PRIVATE_PRS"):  # CI passes unset repo variables as ""
        hidden_prs, hidden_repos = int(os.environ["PROFILE_PRIVATE_PRS"]), int(os.environ["PROFILE_PRIVATE_REPOS"])
    elif os.environ.get("GITHUB_ACTIONS"):
        sys.exit("PROFILE_PRIVATE_PRS / PROFILE_PRIVATE_REPOS unset: CI can't see private repos, refusing to publish low counts")
    if "--private-counts" in sys.argv:
        print(f"PROFILE_PRIVATE_PRS={hidden_prs} PROFILE_PRIVATE_REPOS={hidden_repos}")
        sys.exit(0)
    return len(public) + hidden_prs, public, stars, len(stars) + hidden_repos


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Svg:
    """Character-grid canvas: text at (col, row) plus raw shapes."""

    def __init__(self, height):
        self.h = height
        self.parts = []
        self.used = {False: set(), True: set()}

    def rect(self, x, y, w, h, fill, rx=0, stroke=None):
        s = f' stroke="{stroke}"' if stroke else ""
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}"{s}/>')

    def text(self, x, y, spans):
        """spans: [(text, color, bold[, css class])] drawn left to right from pixel x, baseline y."""
        out = []
        for t, color, bold, *cls in spans:
            if not t:
                continue
            self.used[bold].update(t)
            w = ' font-weight="700"' if bold else ""
            c = f' class="{cls[0]}"' if cls else ""
            out.append(f'<tspan fill="{color}"{w}{c}>{esc(t)}</tspan>')
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" xml:space="preserve">{"".join(out)}</text>')

    def cells(self, col, top, spans):
        """Terminal row at `col` (cells) / `top` (px): spans are (text, fg, bg, bold).
        Every character gets its own cell, like the terminal grid. Backgrounds go down first and
        glyphs on top, as in a terminal, so a wide icon can spill into the next cell."""
        glyphs = []
        for text, fg, bg, bold in spans:
            for ch in text:
                x = PAD + col * CW
                if bg:
                    self.rect(x - 0.05, top, CW + 0.1, CELL_H, bg)
                if ch == ROUND_L:
                    self.parts.append(f'<path d="M{x + CW:.2f},{top:.2f}A{CW:.2f},{CELL_H / 2:.2f} 0 0 0 {x + CW:.2f},{top + CELL_H:.2f}Z" fill="{fg}"/>')
                elif ch == ROUND_R:
                    self.parts.append(f'<path d="M{x:.2f},{top:.2f}A{CW:.2f},{CELL_H / 2:.2f} 0 0 1 {x:.2f},{top + CELL_H:.2f}Z" fill="{fg}"/>')
                elif ch != " ":
                    self.used[bold].add(ch)
                    w = ' font-weight="700"' if bold else ""
                    glyphs.append(f'<text x="{x:.2f}" y="{top + BASE:.2f}" fill="{fg}"{w}>{esc(ch)}</text>')
                col += 1
        self.parts += glyphs
        return col

    def render(self, title, embed=True):
        """embed=False: inline in site/index.html, which supplies the font once for every SVG."""
        if not embed:
            return (f'<svg viewBox="0 0 {W} {self.h}" width="{W}" height="{self.h}"><title>{esc(title)}</title>'
                    + "".join(self.parts) + "</svg>")
        faces = []
        for bold, chars in self.used.items():
            if chars:
                faces.append(font_face(bold, chars))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {self.h}" width="{W}" height="{self.h}" role="img">'
                f"<title>{esc(title)}</title>"
                f'<style>{"".join(faces)} {TEXT_CSS}</style>'
                + "".join(self.parts) + "</svg>")


def font_face(bold, chars):
    font = TTFont(FONTS[bold], recalcTimestamp=False)  # same bytes every run, so the daily job only commits real changes
    opts = subset.Options()
    opts.flavor = "woff"
    opts.layout_features = []
    sub = subset.Subsetter(opts)
    sub.populate(text="".join(chars))
    sub.subset(font)
    buf = io.BytesIO()
    font.flavor = "woff"
    font.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:jbm;font-weight:{700 if bold else 400};src:url(data:font/woff;base64,{b64}) format('woff')}}"


def window(rows, title, open_bottom=False):
    """A ghostty window: title bar with traffic lights, `rows` lines of body.
    open_bottom: no bottom edge; the tmux bar SVG below closes the window."""
    top = 38
    svg = Svg(top + PAD + rows * LH + (0 if open_bottom else PAD - 6))
    svg.rect(0.5, 0.5, W - 1, svg.h + (40 if open_bottom else -1), BG, rx=12, stroke=BORDER)
    svg.rect(0.5, 0.5, W - 1, top, BG1, rx=12)
    svg.rect(0.5, top - 12, W - 1, 12.5, BG1)
    for i, c in enumerate((RED, SAND, OLIVE)):
        svg.parts.append(f'<circle cx="{22 + i * 20}" cy="{top / 2}" r="6" fill="{c}"/>')
    tw = len(title) * CW
    svg.text((W - tw) / 2, top / 2 + 5, [(title, DIM, False)])
    return svg, top + PAD + FS


def line(svg, y0, row, spans, col=0):
    svg.text(PAD + col * CW, y0 + row * LH, spans)


JK = [
    "    ██  ██   ██",
    "    ██  ██  ██ ",
    "    ██  ██ ██  ",
    "    ██  █████  ",
    "██  ██  ██  ██ ",
    " ████   ██   ██",
]
JK_COLORS = [ORANGE, ORANGE, RED, RED, SAND, SAND]


ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
RECOLOR = {"rust": FG, "apple": FG, "apachekafka": FG, "ubuntu": "#E95420"}  # black logos, invisible on BG


def logo(name, x, top, size=15):
    """A Devicon logo as a nested <svg>, so it scales into a size×size square.
    name.png instead (macOS app icons, pulled from each .app bundle) is embedded as an <image>."""
    png = os.path.join(ICONS, name + ".png")
    if os.path.exists(png):
        with open(png, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        return f'<image x="{x:.1f}" y="{top:.1f}" width="{size}" height="{size}" href="data:image/png;base64,{b64}"/>'
    with open(os.path.join(ICONS, name + ".svg")) as f:
        src = f.read()
    open_tag = src[src.index("<svg"): src.index(">", src.index("<svg")) + 1]
    viewbox = open_tag.split('viewBox="')[1].split('"')[0]
    inner = src[src.index(open_tag) + len(open_tag): src.rindex("</svg>")]
    if name in RECOLOR:
        inner = f'<g fill="{RECOLOR[name]}">{inner.replace("#231f20", RECOLOR[name])}</g>'
    return f'<svg x="{x:.1f}" y="{top:.1f}" width="{size}" height="{size}" viewBox="{viewbox}">{inner}</svg>'


def icons(items, sep="  "):
    """[(logo, label)] → (text spans with a 2-cell gap per logo, [(col offset, logo)])."""
    spans, logos, col = [], [], 0
    for i, (name, label) in enumerate(items):
        text = "   " + label + (sep if i < len(items) - 1 else "")
        logos.append((col, name))
        spans.append((text, FG, False))
        col += len(text)
    return spans, logos


def hero(merged, repos, site=False):
    info = [
        ("builds", "product & data systems"),
        ("focus", "data platform · payments · internal tools"),
        ("stack", icons([("python", "python"), ("rust", "rust"), ("haskell", "haskell"),
                         ("typescript", "typescript"), ("react", "react")])),
        ("data", icons([("clickhouse", "clickhouse"), ("postgresql", "postgres"), ("apachekafka", "kafka"),
                        ("kubernetes", "k8s"), ("googlecloud", "gcp"), ("amazonwebservices", "aws")])),
        ("os", icons([("ubuntu", "ubuntu"), ("fedora", "fedora"), ("archlinux", "arch"), ("apple", "macOS")],
                     sep=" → ")),
        ("wm", "hyprland → rift"),
        ("term", icons([("ghostty", "ghostty"), ("kitty", "kitty"), ("rex", "rex")])),
        ("mux", icons([("tmux", "tmux")])),
        ("editor", "neovim · lazyvim"),
        ("shell", "zsh + starship"),
        ("prs", f"{merged} merged across {repos} repos"),
    ]
    rows = 2 + 2 + len(info) + 3
    svg, y = window(rows, "karthikeyan — tmux", open_bottom=True)
    line(svg, y, 0, [("❯ ", ORANGE, True), ("fastfetch", FG, False)])
    left, right = 2, 24
    cw = 11.4
    ch = cw * FS * 1.32 / CW
    x0 = PAD + ((right - 2) * CW - len(JK[0]) * cw) / 2
    y0 = y + (2 * LH - FS + (4 + len(info)) * LH) / 2 - len(JK) * ch / 2
    paths = {}
    for i, (art, c) in enumerate(zip(JK, JK_COLORS)):
        for j, cell in enumerate(art):
            if cell == "█":
                paths.setdefault(c, []).append(f"M{x0 + j * cw:.2f},{y0 + i * ch:.2f}h{cw + 0.05:.2f}v{ch + 0.05:.2f}h-{cw + 0.05:.2f}z")
    for c, d in paths.items():
        svg.parts.append(f'<path d="{"".join(d)}" fill="{c}"/>')
    line(svg, y, 2, [("karthikeyan", ORANGE, True), ("@", DIM, False), (LOGIN.lower(), FG, True)], right)
    line(svg, y, 3, [("─" * 37, MUTED, False)], right)
    for i, (k, v) in enumerate(info):
        spans, logos = v if isinstance(v, tuple) else ([(v, FG, False)], [])
        line(svg, y, 4 + i, [(f"{k:<8}", ORANGE, True)] + spans, right)
        for col, name in logos:
            svg.parts.append(logo(name, PAD + (right + 8 + col) * CW + 0.9, y + (4 + i) * LH - 12.5))
    for i, c in enumerate(ANSI[:8]):
        svg.rect(PAD + (right + i * 3) * CW, y + (5 + len(info)) * LH - FS + 2, 3 * CW - 3, LH - 6, c, rx=3)
    return svg.render("fastfetch: Karthikeyan - product & data systems", embed=not site)

TABS = ["about", "oss", "work", "rice"]
SESSION = "karthikeyan"


def tab(name, idx, active):
    """window-status-(current-)format from .tmux.conf, as cells."""
    if active:
        return [(" ", FG, None, False), (ROUND_L, BG1, None, False), (name, FG, BG1, True), (" ", FG, BG1, True),
                (" " + str(idx), BG, ORANGE, True), (ROUND_R, ORANGE, None, False), (" ", FG, None, False)]
    return [(f"  {name}  ", FG, None, False), (str(idx), DIM, None, False), ("  ", FG, None, False)]


def status_right():
    return [
        (" main \uf418 ", DIM, None, False),                        # git-branch.sh
        ("· ", BG1, None, False),                                    # @thm_dim
        (" ", FG, None, False), (ROUND_L, BG1, None, False),          # kube-context.sh pill (gcloud)
        ("\U000f11f6 IN", FG, BG1, False), (ROUND_R, BG1, None, False), (" ", FG, None, False),
    ]


def bar(active):
    """The status line. It also closes the frame of the window above it.
    Returns the canvas and the tab boundaries: where tab 1 starts, then where each tab ends."""
    h = round(CELL_H + 14, 1)
    svg = Svg(h)
    svg.rect(0.5, -40, W - 1, h + 39.5, BG, rx=12, stroke=BORDER)
    col = svg.cells(0, 0, [(" ", FG, None, False), (TMUX, BAND, None, False), (" ", FG, None, False),
                           (SESSION, FG, None, False), ("   ", FG, None, False)])
    edges = [PAD + col * CW]
    for i, name in enumerate(TABS, 1):
        col = svg.cells(col, 0, tab(name, i, name == active))
        edges.append(PAD + col * CW)
    right = status_right()
    svg.cells(COLS - sum(len(t) for t, *_ in right), 0, right)
    return svg, edges


def bar_segments(active):
    """Cut the status line at tab edges: one SVG per tab so each can be its own README link."""
    svg, edges = bar(active)
    h = svg.h
    cuts = [0] + edges[1:-1] + [W]
    out = []
    for i in range(len(TABS)):
        x0, w = cuts[i], cuts[i + 1] - cuts[i]
        body = svg.render(f"tmux window {i + 1}: {TABS[i]}")
        body = body.replace(f'viewBox="0 0 {W} {h}" width="{W}"', f'viewBox="{x0:.2f} 0 {w:.2f} {h}" width="{w:.2f}"', 1)
        out.append((body, w))
    return out

def oss(merged, public, stars, site=False):
    shown = public[:8]
    rows = 2 + len(shown) + 3
    svg, y = window(max(rows, SITE_ROWS) if site else rows, "2:oss — git log", open_bottom=site)
    line(svg, y, 0, [("❯ ", ORANGE, True), ("git log ", FG, False), ("--merged --author=", DIM, False), (LOGIN, FG, False)])
    for i, p in enumerate(shown):
        repo = p["repository"]["nameWithOwner"]
        star = f"★{stars[repo] / 1000:.1f}k" if stars[repo] >= 1000 else f"★{stars[repo]}"
        title = p["title"].strip()
        room = COLS - 2 - 11 - 14 - 8
        title = title if len(title) <= room else title[: room - 1] + "…"
        line(svg, y, 2 + i, [
            ("* ", ORANGE, True), (p["closedAt"][:10] + " ", DIM, False),
            (f"{repo.split('/')[1][:13]:<14}", SAND, True), (f"{star:<7}", OLIVE, False), (title, FG, False)])
        if site:
            svg.parts[-1] = f'<a href="{esc(p["url"])}">{svg.parts[-1]}</a>'
    hidden = merged - len(public)
    line(svg, y, 3 + len(shown), [("+ ", ORANGE, True), (str(hidden), ORANGE, True),
                                  (" more merged in private repos", DIM, False)])
    return svg.render(f"{len(public)} public merged pull requests, {hidden} more in private repos", embed=not site)

PANES = [
    ("data platform · maintainer + on-call", [
        "manage production **ClickHouse** on **VMs**",
        "tuning **CPU**, **RAM**, **IOPS** and **merges**",
        "**Grafana** + **VictoriaMetrics** observability",
        "**ETL** on **GCP** + **AWS** via **k8s** (**GKE**, **EKS**)",
        "**Rust** service for real-time **Kafka** aggregates",
        "debug issues across the ingest pipeline:",
        "  **Redis** KV →",
        "    drainer →",
        "      **Postgres** →",
        "        drainer →",
        "          **Kafka** →",
        "            **ClickHouse**",
    ], "clickhouse · kafka · rust · k8s · grafana"),
    ("payments & reconciliation", [
        "**settlement** + **reconciliation** systems",
        "**gateway** integrations and **payouts**",
    ], "sql · react · typescript"),
    ("product & internal tools", [
        "internal **analytics** + **ops dashboards**",
        "tools that streamline **config** workflows",
        "internal platform **releases**",
    ], "react · ts · haskell · rust"),
]


def marked(text):
    """'a **b** c' → spans with b bold in SAND."""
    return [(t, SAND if i % 2 else FG, bool(i % 2)) for i, t in enumerate(text.split("**"))]


def pane(svg, x, y, w, h, n, title, items, stack, active):
    """One tmux pane. On the site, CSS classes let a click move the focus colours between panes;
    filled with BG so the whole pane is clickable."""
    start = len(svg.parts)
    svg.parts.append(f'<rect class="pb" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" fill="{BG}" '
                     f'stroke="{BAND if active else BORDER}"/>')
    label = f" {n} {title} "
    svg.rect(x + 14, y - 8, len(label) * CW, 16, BG)
    svg.text(x + 14, y + 5, [(f" {n} ", ORANGE if active else DIM, True, "pn"), (title + " ", ORANGE if active else DIM, True, "pt")])
    ty = y + 28 - LH
    for i, it in enumerate(items):
        more = it.startswith("  ")
        ty += LH if more or i == 0 else LH + 6  # extra gap between points, not inside a wrapped one
        lead = ("  ", FG, False) if more else ("› ", ORANGE, False)
        svg.text(x + 16, ty, [lead] + marked(it[2:] if more else it))  # keep a continuation's own indent
    svg.text(x + 16, y + h - 14, [(stack, DIM, False)])
    svg.parts[start:] = [f'<g class="pane{" on" if active else ""}">{"".join(svg.parts[start:])}</g>']


def work(site=False):
    svg, y = window(SITE_ROWS if site else 16, "3:work — tmux", open_bottom=site)
    top = 38 + 14
    body_h = svg.h - top - 18
    lw = 47 * CW + 26
    gap = 10
    left_x, right_x = PAD - 6, PAD - 6 + lw + gap
    rw = W - right_x - PAD + 6
    half = (body_h - gap) / 2
    t, items, stack = PANES[0]
    pane(svg, left_x, top, lw, body_h, 1, t, items, stack, True)
    for i, (t, items, stack) in enumerate(PANES[1:]):
        pane(svg, right_x, top + i * (half + gap), rw, half, i + 2, t, items, stack, False)
    return svg.render("Work: payments & reconciliation, product & internal tools, data platform", embed=not site)


# ── rice: what's in ~/dotfiles ───────────────────────────────────────────────

RICE = [
    ("tmux", "status bar, agent icons, popups"), ("nvim", "lazyvim, on-demand LSP, ctags"),
    ("ghostty", "cursor-tail shader"), ("kitty", "nerd-font symbol maps"),
    ("starship", "themed prompt"), ("yazi", "file manager"), ("rift", "tiling wm on macOS"),
    ("zsh", "aliases, work helpers"), ("btop", "themed"), ("bin/theme", "one command re-themes everything"),
]


def rice(site=False):
    rows = 2 + len(RICE) + 1
    svg, y = window(max(rows, SITE_ROWS) if site else rows, "4:rice — ~/dotfiles", open_bottom=site)
    line(svg, y, 0, [("❯ ", ORANGE, True), ("eza --tree ", FG, False), ("~/dotfiles", SAND, True)])
    for i, (name, what) in enumerate(RICE):
        branch = "└── " if i == len(RICE) - 1 else "├── "
        line(svg, y, 2 + i, [(branch, MUTED, False), (f"{name:<12}", ORANGE if "/" in name else SAND, True), (what, DIM, False)])
    return svg.render("dotfiles: tmux, neovim, ghostty, kitty, starship, yazi, rift, zsh", embed=not site)


# browser tab icon: a ❯_ prompt, as shapes so it's crisp at 16px
FAVICON = "data:image/svg+xml," + (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="{BG1}"/>'
    f'<path d="M8 9l7 7-7 7" fill="none" stroke="{ORANGE}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>'
    f'<path d="M18 23h7" stroke="{SAND}" stroke-width="3.5" stroke-linecap="round"/></svg>'
).replace("#", "%23").replace("<", "%3C").replace(">", "%3E").replace('"', "'")

PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>karthikeyan — tmux</title>
<link rel="icon" href="{favicon}">
<style>{faces} {text_css}
html{{color-scheme:dark;background:#0b0908}}
body{{margin:0;min-height:100dvh;display:grid;place-items:center;padding:24px 16px;box-sizing:border-box}}
main{{width:min(100%, calc((100dvh - 96px) * {aspect:.4f}))}} /* as wide as the window height allows: the SVGs scale */
svg{{display:block;width:100%;height:auto}}
svg a{{cursor:pointer}} svg a:hover rect{{fill:{fg};fill-opacity:.05}} svg a:hover tspan{{text-decoration:underline}}
p{{font:12px jbm,ui-monospace,monospace;color:{dim};text-align:center;margin:14px 0 0}}
.pane{{cursor:pointer}} .pane .pb{{stroke:{border}}} .pane .pn,.pane .pt{{fill:{dim}}}
.pane.on .pb{{stroke:{band}}} .pane.on .pn{{fill:{orange}}} .pane.on .pt{{fill:{orange}}}
</style>
<main>
{windows}
<p>click a window or press 1–4 · <a href="https://github.com/{login}" style="color:inherit">github.com/{login}</a></p>
</main>
<script>
// tmux windows: the hash picks one (#oss), so links can open a window and back/forward walk them
const tabs = {tabs};
const show = () => {{
  const w = tabs.includes(location.hash.slice(1)) ? location.hash.slice(1) : tabs[0];
  for (const s of document.querySelectorAll("section")) s.hidden = s.id !== "w-" + w;
}};
addEventListener("hashchange", show);
addEventListener("keydown", e => {{
  if (!e.metaKey && !e.ctrlKey && !e.altKey && tabs[e.key - 1]) location.hash = tabs[e.key - 1];
}});
show();
// tmux select-pane: clicking a pane moves the focus border to it
for (const p of document.querySelectorAll(".pane"))
  p.addEventListener("click", () => {{
    for (const q of p.parentNode.querySelectorAll(".pane")) q.classList.toggle("on", q === p);
  }});
</script>
</html>
"""


def site(merged, public, stars, repos):
    """site/index.html: the same windows, inline, one shown at a time; the bar's tabs switch them."""
    panels = [hero(merged, repos, True), oss(merged, public, stars, True), work(True), rice(True)]
    windows = []
    for i, (name, panel) in enumerate(zip(TABS, panels)):
        svg, edges = bar(name)
        for j, (x0, x1) in enumerate(zip(edges, edges[1:])):
            svg.parts.append(f'<a href="#{TABS[j]}" aria-label="window {j + 1}: {TABS[j]}">'
                             f'<rect x="{x0:.1f}" y="0" width="{x1 - x0:.1f}" height="{svg.h}" fill="transparent"/></a>')
        hidden = "" if i == 0 else " hidden"
        windows.append(f'<section id="w-{name}"{hidden}>{panel}{svg.render(f"tmux window {i + 1}: {name}", embed=False)}</section>')
    windows = "\n".join(windows)
    chars = set(windows)  # every character in the markup: a superset of what's drawn, so nothing renders as tofu
    return PAGE.format(faces=font_face(False, chars) + font_face(True, chars), text_css=TEXT_CSS, favicon=FAVICON, fg=FG, dim=DIM, border=BORDER, band=BAND, orange=ORANGE,
                       aspect=W / (38 + PAD + SITE_ROWS * LH + round(CELL_H + 14, 1)),  # window + bar
                       login=LOGIN, tabs=json.dumps(TABS), windows=windows)


def main():
    os.makedirs(OUT, exist_ok=True)
    merged, public, stars, repos = prs()
    site_dir = os.path.join(os.path.dirname(OUT), "site")
    os.makedirs(site_dir, exist_ok=True)
    with open(os.path.join(site_dir, "index.html"), "w") as f:
        f.write(site(merged, public, stars, repos))
    files = {"hero.svg": hero(merged, repos)}  # the README shows only the fastfetch window; the rest lives on the site
    widths = []
    for i, (body, w) in enumerate(bar_segments("about")):
        files[f"bar-{i + 1}.svg"] = body
        widths.append(w)
    for name, body in files.items():
        with open(os.path.join(OUT, name), "w") as f:
            f.write(body)
    # README widths are percentages so the bar slices scale together with the window
    print(" ".join(f"{int(100000 * w / W) / 1000:.3f}" for w in widths))


if __name__ == "__main__":
    main()
