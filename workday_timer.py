#!/usr/bin/env python3
"""
WorkDay Timer  —  Aesthetic wallpaper stopwatch for a 9-hour workday.

Records the first login time each day; updates your desktop wallpaper
with a glowing circular timer every 60 seconds.

Usage:
  python workday_timer.py             # Run (or resume today's timer)
  python workday_timer.py --install   # Add to Windows startup (Task Scheduler)
  python workday_timer.py --uninstall # Remove from startup
  python workday_timer.py --reset     # Restart today's login time to right now
"""

import sys, os

# ── Auto-install Pillow ───────────────────────────────────────────────────────
try:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
except ImportError:
    print("Installing Pillow (one-time)...")
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "Pillow"])
    from PIL import Image, ImageDraw, ImageFont, ImageFilter

import ctypes, json, math, time, datetime, random, subprocess
from pathlib import Path

# ═══════════════════════════════════════════════════════════════════════════════
#  Configuration
# ═══════════════════════════════════════════════════════════════════════════════
WORK_HOURS     = 9            # Target hours per day
UPDATE_SECS    = 60           # Wallpaper refresh interval (seconds)
STATE_FILE     = Path.home() / ".workday_timer.json"
WALLPAPER_FILE = Path.home() / ".workday_wallpaper.png"
TASK_NAME      = "WorkDayTimer"
SCRIPT_PATH    = Path(__file__).resolve()

# Palette  (R, G, B)
C_BG      = (8,   8,   16)
C_RING_BG = (22,  22,  42)
C_CYAN    = (0,   210, 255)
C_GREEN   = (0,   255, 130)
C_WHITE   = (240, 245, 255)
C_GREY    = (110, 110, 155)
C_DIM     = (35,  35,  60)

# ═══════════════════════════════════════════════════════════════════════════════
#  State  (persist first-login time across restarts)
# ═══════════════════════════════════════════════════════════════════════════════

def _load() -> dict:
    try:
        if STATE_FILE.exists():
            return json.loads(STATE_FILE.read_text())
    except Exception:
        pass
    return {}

def _save(state: dict):
    STATE_FILE.write_text(json.dumps(state))

def get_login_time(reset: bool = False) -> datetime.datetime:
    state = _load()
    today = datetime.date.today().isoformat()
    if reset or state.get("date") != today:
        t = datetime.datetime.now()
        _save({"date": today, "login_time": t.isoformat()})
        return t
    return datetime.datetime.fromisoformat(state["login_time"])

# ═══════════════════════════════════════════════════════════════════════════════
#  Windows helpers
# ═══════════════════════════════════════════════════════════════════════════════

def screen_size() -> tuple:
    u = ctypes.windll.user32
    return u.GetSystemMetrics(0), u.GetSystemMetrics(1)

def apply_wallpaper(path: Path):
    ctypes.windll.user32.SystemParametersInfoW(20, 0, str(path), 3)

def best_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    names = (["segoeuib", "arialbd", "calibrib", "verdanab"] if bold
             else ["segoeui",  "arial",   "calibri",  "verdana"])
    for n in names:
        p = f"C:/Windows/Fonts/{n}.ttf"
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()

# ═══════════════════════════════════════════════════════════════════════════════
#  Drawing helpers
# ═══════════════════════════════════════════════════════════════════════════════

def center_text(draw, cx: int, y: int, text: str, font, color) -> int:
    bb = draw.textbbox((0, 0), text, font=font)
    draw.text((cx - (bb[2] - bb[0]) // 2, y), text, font=font, fill=color)
    return bb[3] - bb[1]

def glow_arc(img: Image.Image, cx, cy, radius, width, a0, a1, color) -> Image.Image:
    """Draw a glowing arc via RGBA compositing + blur."""
    if a1 <= a0:
        return img
    W, H  = img.size
    r, g, b = color
    spread = width * 4

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld    = ImageDraw.Draw(layer)

    # Soft halo
    steps = max(4, spread // 3)
    for i in range(steps):
        alpha = int(55 * i / steps)
        ro_range = range(-(width + i * 2), width + i * 2 + 1, 3)
        for ro in ro_range:
            rv = radius + ro
            if rv < 1:
                continue
            ld.arc([cx-rv, cy-rv, cx+rv, cy+rv],
                   start=a0, end=a1, fill=(r, g, b, alpha), width=2)

    layer = layer.filter(ImageFilter.GaussianBlur(radius=max(2, width // 2)))

    # Crisp arc on top of glow
    sd = ImageDraw.Draw(layer)
    for ro in range(-width // 2, width // 2 + 1):
        rv = radius + ro
        if rv < 1:
            continue
        sd.arc([cx-rv, cy-rv, cx+rv, cy+rv],
               start=a0, end=a1, fill=(r, g, b, 255), width=2)

    base = img.convert("RGBA")
    return Image.alpha_composite(base, layer).convert("RGB")

# ═══════════════════════════════════════════════════════════════════════════════
#  Renderer
# ═══════════════════════════════════════════════════════════════════════════════

_STARS = None

def _build_stars(W, H, n=280):
    rng = random.Random(0xCAFE_BABE)
    return [
        (rng.randint(0, W-1), rng.randint(0, H-1),
         rng.randint(0, 1),   rng.randint(18, 65))
        for _ in range(n)
    ]

def render(login_time: datetime.datetime, W: int, H: int) -> Image.Image:
    global _STARS
    if _STARS is None:
        _STARS = _build_stars(W, H)

    img  = Image.new("RGB", (W, H), C_BG)
    draw = ImageDraw.Draw(img)

    # ── Time math ─────────────────────────────────────────────────────────────
    now      = datetime.datetime.now()
    total_s  = max(0, int((now - login_time).total_seconds()))
    target_s = WORK_HOURS * 3600
    progress = min(1.0, total_s / target_s)
    done     = progress >= 1.0
    accent   = C_GREEN if done else C_CYAN

    hrs, r1    = divmod(total_s, 3600)
    mins, secs = divmod(r1, 60)

    end_time = login_time + datetime.timedelta(hours=WORK_HOURS)
    rem_s    = max(0, int((end_time - now).total_seconds()))
    rh, r2   = divmod(rem_s, 3600)
    rm, _    = divmod(r2, 60)

    cx, cy  = W // 2, H // 2
    ring_r  = int(min(W, H) * 0.27)
    ring_w  = max(8, ring_r // 18)

    # ── Star field ────────────────────────────────────────────────────────────
    for sx, sy, sr, sv in _STARS:
        draw.ellipse([sx-sr, sy-sr, sx+sr, sy+sr], fill=(sv, sv, min(255, sv+15)))

    # ── Ring background track ─────────────────────────────────────────────────
    for ro in range(-ring_w // 2, ring_w // 2 + 1):
        rv = ring_r + ro
        draw.arc([cx-rv, cy-rv, cx+rv, cy+rv], 0, 360, fill=C_RING_BG, width=1)

    # ── 9-hour tick marks ─────────────────────────────────────────────────────
    for i in range(9):
        rad    = math.radians(-90 + i * 40)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        inner  = ring_r - ring_w - 6
        outer  = ring_r + ring_w + 6
        tick_c = accent if (i / 9) < progress else C_DIM
        draw.line(
            [(cx + inner*cos_a, cy + inner*sin_a),
             (cx + outer*cos_a, cy + outer*sin_a)],
            fill=tick_c, width=3
        )

    # ── Glowing progress arc ──────────────────────────────────────────────────
    if progress > 0:
        end_a = -90 + 360 * progress
        img   = glow_arc(img, cx, cy, ring_r, ring_w, -90, end_a, accent)
        draw  = ImageDraw.Draw(img)

    # ── Moving end-cap dot ────────────────────────────────────────────────────
    if 0 < progress < 1.0:
        a      = math.radians(-90 + 360 * progress)
        cap_x  = cx + ring_r * math.cos(a)
        cap_y  = cy + ring_r * math.sin(a)
        rc     = ring_w // 2 + 3
        draw.ellipse([cap_x-rc, cap_y-rc, cap_x+rc, cap_y+rc], fill=accent)

    # ── Fonts (proportional to ring size) ────────────────────────────────────
    f_time  = best_font(max(24, ring_r // 3),  bold=True)
    f_label = best_font(max(14, ring_r // 9))
    f_small = best_font(max(11, ring_r // 12))

    # ── Date  (top of screen) ─────────────────────────────────────────────────
    center_text(draw, cx, H // 14,
                now.strftime("%A,  %d %B %Y"), f_label, C_GREY)

    # ── "ELAPSED" label ───────────────────────────────────────────────────────
    label_y = cy - ring_r // 2 - ring_r // 5
    center_text(draw, cx, label_y, "E L A P S E D", f_small, C_GREY)

    # ── Main HH:MM:SS ─────────────────────────────────────────────────────────
    time_str = f"{hrs:02d}:{mins:02d}:{secs:02d}"
    bb  = draw.textbbox((0, 0), time_str, font=f_time)
    tw  = bb[2] - bb[0]
    th  = bb[3] - bb[1]
    draw.text((cx - tw // 2, cy - th // 2), time_str,
              font=f_time, fill=accent if done else C_WHITE)

    # ── Progress percentage ───────────────────────────────────────────────────
    pct_y = cy + ring_r // 2 + ring_r // 10
    center_text(draw, cx, pct_y, f"{int(progress * 100)}%", f_label, accent)

    # ── Info row ──────────────────────────────────────────────────────────────
    info_y = cy + ring_r + ring_r // 5
    if done:
        center_text(draw, cx, info_y,
                    "Workday complete!  Great work.", f_label, C_GREEN)
    else:
        center_text(draw, cx, info_y,
                    f"{rh}h {rm:02d}m remaining", f_label, accent)

    sub_y = info_y + ring_r // 7
    center_text(draw, cx, sub_y,
                f"Login {login_time.strftime('%H:%M')}  ·  End {end_time.strftime('%H:%M')}",
                f_small, C_GREY)

    return img

# ═══════════════════════════════════════════════════════════════════════════════
#  Timer loop
# ═══════════════════════════════════════════════════════════════════════════════

def run_timer(login_time: datetime.datetime):
    W, H  = screen_size()
    end_t = login_time + datetime.timedelta(hours=WORK_HOURS)
    print(f"  Login  : {login_time.strftime('%H:%M:%S')}")
    print(f"  End at : {end_t.strftime('%H:%M:%S')}")
    print(f"  Screen : {W}x{H}  |  refresh every {UPDATE_SECS}s")
    print(f"  Press Ctrl+C to stop\n")

    while True:
        try:
            img = render(login_time, W, H)
            img.save(str(WALLPAPER_FILE))
            apply_wallpaper(WALLPAPER_FILE)

            now = datetime.datetime.now()
            s   = max(0, int((now - login_time).total_seconds()))
            h, r = divmod(s, 3600)
            m, sc = divmod(r, 60)
            pct  = min(100, int(s / (WORK_HOURS * 3600) * 100))
            print(f"\r  [{now.strftime('%H:%M:%S')}]  {h:02d}:{m:02d}:{sc:02d} elapsed  ({pct}%)    ",
                  end="", flush=True)
        except Exception as e:
            print(f"\n  [error] {e}")

        time.sleep(UPDATE_SECS)

# ═══════════════════════════════════════════════════════════════════════════════
#  Startup installer / uninstaller
# ═══════════════════════════════════════════════════════════════════════════════

def install():
    py  = Path(sys.executable)
    pyw = py.parent / "pythonw.exe"
    exe = str(pyw if pyw.exists() else py)

    # VBS launcher — runs python hidden (no console window)
    vbs = WALLPAPER_FILE.parent / "workday_timer_run.vbs"
    vbs.write_text(
        f'CreateObject("WScript.Shell").Run "{exe} ""{SCRIPT_PATH}""", 0, False\n'
    )

    res = subprocess.run(
        ["schtasks", "/Create", "/F",
         "/TN", TASK_NAME,
         "/TR", f'wscript.exe "{vbs}"',
         "/SC", "ONLOGON",
         "/DELAY", "0:00:20"],   # 20-second grace after login
        capture_output=True, text=True
    )
    if res.returncode == 0:
        print(f"  Task Scheduler: '{TASK_NAME}' will run silently at every login.")
    else:
        # Fallback: Windows Startup folder
        startup = (
            Path(os.environ.get("APPDATA", ""))
            / "Microsoft/Windows/Start Menu/Programs/Startup"
        )
        dst = startup / "WorkDayTimer.vbs"
        dst.write_text(vbs.read_text())
        print(f"  Fallback: placed in Startup folder -> {dst}")
        if res.stderr.strip():
            print(f"  (schtasks said: {res.stderr.strip()})")

    print(f"  VBS launcher   : {vbs}")

def uninstall():
    res = subprocess.run(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        capture_output=True, text=True
    )
    print("  Removed from Task Scheduler." if res.returncode == 0
          else f"  Not found in Task Scheduler: {res.stderr.strip()}")

    startup = (
        Path(os.environ.get("APPDATA", ""))
        / "Microsoft/Windows/Start Menu/Programs/Startup/WorkDayTimer.vbs"
    )
    if startup.exists():
        startup.unlink()
        print("  Removed from Startup folder.")

# ═══════════════════════════════════════════════════════════════════════════════
#  Entry point
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    args = set(sys.argv[1:])
    print("-" * 50)
    print("  WorkDay Timer")
    print("-" * 50)

    if "--install"   in args: install();   return
    if "--uninstall" in args: uninstall(); return

    login_time = get_login_time(reset="--reset" in args)
    try:
        run_timer(login_time)
    except KeyboardInterrupt:
        print("\n\n  Timer stopped.")

if __name__ == "__main__":
    main()
