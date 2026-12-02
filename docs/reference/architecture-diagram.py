#!/usr/bin/env python3
"""Draws architecture-light.svg and architecture-dark.svg from the one layout below.

Edit the layout here, then run `python3 docs/reference/architecture-diagram.py` from the repository
root and commit the script and both SVGs together. Each palette names a role, not a color, so the
two variants cannot drift apart: a box exists in both or in neither.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent

PALETTES = {
    "light": {
        "page": "#ffffff", "card": "#ffffff", "home": "#f6f8fa", "floor": "#eaeef2",
        "text": "#1f2328", "muted_text": "#57606a", "muted_stroke": "#57606a", "arrow": "#8c959f",
        "base_fill": "#ddf4ff", "base": "#0969da",
        "private_fill": "#fff8c5", "private": "#9a6700",
        "check_fill": "#dafbe1", "check": "#1a7f37",
    },
    "dark": {
        "page": "#0d1117", "card": "#0d1117", "home": "#161b22", "floor": "#21262d",
        "text": "#e6edf3", "muted_text": "#a7aeb7", "muted_stroke": "#9198a1", "arrow": "#6e7681",
        "base_fill": "#0c2d6b", "base": "#4493f8",
        "private_fill": "#3b2e0a", "private": "#d29922",
        "check_fill": "#0f2e1a", "check": "#3fb950",
    },
}

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

WIDTH, HEIGHT = 1000, 812

TITLE = "How the dotfiles reach a machine"
DESC = (
    "Two chezmoi sources apply into one home directory. The public base, published on GitHub, "
    "supplies every mechanism: shell, editor, git, Claude Code configuration, command-line tools, "
    "the session fleet and background services. Every apply passes a gate first: the fast and "
    "critical test suites run through Nx, which replays the suites a change did not touch from its "
    "cache, and a failure writes nothing. The other slow suites run after the apply. A private "
    "layer, one per domain and never published, supplies identity, "
    "secrets, hosts and the domain's own context, including its knowledge base rules, through four "
    "seams: fragment files under ~/.dotlocal, chezmoi data, the repository manifest, and "
    "environment variables. System packages are installed first, underneath both. Checks run on "
    "every commit, before a change lands, around every apply, nightly, and against the machine's "
    "own Claude Code build."
)

# The six areas of the home directory, in reading order: (title, two lines, the domain's seam).
AREAS = [
    ("Shell & editor", "zsh · tmux · Neovim · Ghostty", "runtimes pinned by mise",
     "~/.dotlocal/zshrc"),
    ("Git", "config · delta · worktrunk", "secret scan · leak guard · spelling",
     "~/.dotlocal/gitconfig"),
    ("Claude Code", "standards · skills · settings merge", "sandbox grants for each tool",
     "~/.dotlocal/claude/ · KB rules"),
    ("Tools in ~/.local/bin", "linters · doctors · kb · land", "loop-time · seam-probe",
     "manifest · env vars"),
    ("Session fleet", "fleet-canonicals · handoffs", "request queue outside the sandbox",
     "canonicals in the manifest"),
    ("Background services", "systemd user units · LaunchAgents", "request runner · snapshots · audit",
     "~/.config/<tool>/"),
]


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Svg:
    def __init__(self, p: dict) -> None:
        self.p = p
        self.out: list[str] = []

    def rect(self, x, y, w, h, rx, fill, stroke=None, sw=None, dash=None):
        a = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{self.p[fill]}"'
        if stroke:
            a += f' stroke="{self.p[stroke]}" stroke-width="{sw}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        self.out.append(a + "/>")

    def text(self, x, y, s, size, color="text", bold=False, mono=False, anchor="start"):
        self.out.append(
            f'<text x="{x}" y="{y}" font-family="{MONO if mono else SANS}" font-size="{size}" '
            f'font-weight="{"bold" if bold else "normal"}" fill="{self.p[color]}" '
            f'text-anchor="{anchor}">{esc(s)}</text>'
        )

    def line(self, x1, y1, x2, y2, color, sw, dash=None, arrow=False):
        a = f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{self.p[color]}" stroke-width="{sw}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if arrow:
            a += ' marker-end="url(#arrow)"'
        self.out.append(a + "/>")


def draw(p: dict) -> str:
    s = Svg(p)
    s.out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" '
        f'height="{HEIGHT}" role="img" aria-labelledby="t d">'
    )
    s.out.append(f'<title id="t">{esc(TITLE)}</title>')
    s.out.append(f'<desc id="d">{esc(DESC)}</desc>')
    s.out.append(
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
        f'markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
        f'fill="{p["arrow"]}"/></marker></defs>'
    )
    s.rect(0, 0, WIDTH, HEIGHT, 12, "page")

    # Row 1: the two sources.
    s.rect(40, 30, 430, 124, 10, "base_fill", "base", 2)
    s.text(62, 62, "Public base", 20, bold=True)
    s.text(200, 62, "this repository · on GitHub", 14, "muted_text")
    s.text(62, 90, "Every mechanism, for every machine:", 15)
    s.text(62, 113, "shell · editor · git · Claude Code · tools", 15)
    s.text(62, 138, "chezmoi apply", 14, bold=True, mono=True)

    s.rect(530, 30, 430, 124, 10, "private_fill", "private", 2, "7 5")
    s.text(552, 62, "Private layer", 20, bold=True)
    s.text(700, 62, "one per domain · never published", 14, "muted_text")
    s.text(552, 90, "Only what a domain owns:", 15)
    s.text(552, 113, "identity · secrets · hosts · its own context", 15)
    s.text(552, 138, "chezmoi-overlay apply", 14, bold=True, mono=True)

    # Row 2: the apply gate under the base, the seams under the private layer.
    s.rect(40, 178, 430, 86, 8, "check_fill", "check", 1.5)
    s.text(62, 204, "apply gate, before anything is written", 14, "muted_text", bold=True)
    s.text(62, 228, "fast and critical suites, Nx-cached", 13, mono=True)
    s.text(62, 248, "a red suite writes nothing", 13, mono=True)

    s.rect(530, 178, 430, 86, 8, "card", "private", 1.5, "7 5")
    s.text(552, 204, "plugs in through four seams", 14, "muted_text", bold=True)
    s.text(552, 228, "~/.dotlocal fragments · chezmoi data", 13, mono=True)
    s.text(552, 248, "repository manifest · environment vars", 13, mono=True)

    s.line(255, 154, 255, 178, "arrow", 2, arrow=True)
    s.line(255, 264, 255, 290, "arrow", 2, arrow=True)
    s.line(745, 154, 745, 178, "arrow", 2, arrow=True)
    s.line(745, 264, 745, 290, "arrow", 2, "6 5", arrow=True)

    # Row 3: the home directory, six areas in a 3 x 2 grid.
    s.rect(40, 292, 920, 392, 10, "home", "muted_stroke", 2)
    s.text(62, 324, "$HOME on each machine", 20, bold=True)
    s.text(938, 324, "one owner per file: the layers never manage the same target", 14,
           "muted_text", anchor="end")
    for i, (title, one, two, seam) in enumerate(AREAS):
        x = 62 + (i % 3) * 298
        y = 342 + (i // 3) * 166
        s.rect(x, y, 280, 150, 8, "card", "base", 1.5)
        s.text(x + 16, y + 28, title, 17, bold=True)
        s.text(x + 16, y + 52, one, 14)
        s.text(x + 16, y + 72, two, 14)
        s.line(x + 16, y + 90, x + 264, y + 90, "private", 1.5, "4 4")
        s.text(x + 16, y + 110, "domain plugs in:", 12, "muted_text")
        s.text(x + 16, y + 132, seam, 13, mono=True)

    # Row 4: what sits under both layers, and the checks around them.
    s.rect(40, 702, 440, 84, 10, "floor", "muted_stroke", 1.5)
    s.text(62, 734, "System packages, installed first", 17, bold=True)
    s.text(62, 762, "Homebrew Bundle on macOS · the distribution's packages on Linux", 13)

    s.rect(500, 702, 460, 84, 10, "check_fill", "check", 1.5)
    s.text(522, 732, "Checks", 17, bold=True)
    s.text(522, 754, "hooks on every commit · every suite before landing", 13)
    s.text(522, 773, "after each apply · nightly · seam-probe per build", 13)

    s.out.append("</svg>")
    return "\n".join(s.out)


def main() -> None:
    for name, palette in PALETTES.items():
        (HERE / f"architecture-{name}.svg").write_text(draw(palette))


if __name__ == "__main__":
    main()
