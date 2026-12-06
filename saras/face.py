"""
SARAS's animated face (shown on a screen connected to the Pi).

A cute, simple face: white background, big round black eyes with a shine,
pink cheeks and a thin smile. The eyes blink and look around, and the face
changes with SARAS's mood (15 expressions):
  happy, sad, excited, love, surprised, thinking, sleepy, neutral,
  crying, laughing, curious, angry, shy, wink, confused
While SARAS talks the mouth opens and closes. When SARAS is about to go to
sleep, a big countdown is shown.

Press F to toggle fullscreen, Esc or Q to quit.
"""
import math
import random
import threading
import time

from . import config, health

BG = (255, 255, 255)
INK = (0, 0, 0)
SHINE = (255, 255, 255)
CHEEK = (255, 115, 115)
CHEEK_HOT = (255, 80, 80)
TEAR = (90, 170, 255)
HEART = (235, 40, 70)
TONGUE = (255, 120, 130)
HINT = (150, 150, 150)
GREY = (190, 190, 190)

MOODS = ("happy", "sad", "excited", "love", "surprised", "thinking", "sleepy", "neutral",
         "crying", "laughing", "curious", "angry", "shy", "wink", "confused")

STATE_LABELS = {
    "idle": f'Say "Hey {config.ROBOT_NAME}"',
    "listening": "Listening...",
    "thinking": "",
    "speaking": "",
    "sleeping": "",
}


class FaceState:
    """Shared between the robot brain thread and the face drawing loop."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"     # idle / listening / thinking / speaking / sleeping
        self.mood = "happy"     # one of MOODS
        self.subtitle = ""      # still stored (other code sets it) but not drawn
        self.countdown_until = 0.0  # > now: show "going to sleep" countdown
        self.running = True

    def set(self, state=None, mood=None, subtitle=None):
        with self.lock:
            if state is not None:
                self.state = state
            if mood is not None:
                self.mood = mood
            if subtitle is not None:
                self.subtitle = subtitle

    def countdown(self, seconds):
        """Show a sleep countdown for `seconds` (0 = hide it)."""
        with self.lock:
            self.countdown_until = time.time() + seconds if seconds else 0.0
            self.countdown_total = seconds or 1


# ------------------------------------------------------------------ drawing
def _eye(pg, s, cx, cy, r, openness=1.0, shine=True, scale=1.0):
    """Round black eye with a white shine. openness 0..1 (blink)."""
    r = int(r * scale)
    if openness < 0.15:
        pg.draw.line(s, INK, (cx - r, cy), (cx + r, cy), 7)
        return
    h = max(6, int(2 * r * openness))
    pg.draw.ellipse(s, INK, (cx - r, cy - h // 2, 2 * r, h))
    if shine and openness > 0.5:
        sr = int(r * 0.29)
        pg.draw.circle(s, SHINE, (int(cx + r * 0.38), int(cy - h * 0.17)), sr)
        pg.draw.circle(s, SHINE, (int(cx - r * 0.30), int(cy + h * 0.25)), max(3, sr // 3))


def _arc_eye(pg, s, cx, cy, r, up=True, width=8):
    """Closed eye: ^ (up=True, happy) or u (up=False, asleep/content)."""
    if up:
        pg.draw.arc(s, INK, (cx - r, cy - r // 2, 2 * r, r), 0, math.pi, width)
    else:
        pg.draw.arc(s, INK, (cx - r, cy - r, 2 * r, r), math.pi, 2 * math.pi, width)


def _heart(pg, s, cx, cy, size, color):
    pts = []
    for i in range(60):
        t = i / 60 * 2 * math.pi
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * size / 16, cy - y * size / 16))
    pg.draw.polygon(s, color, pts)


def _brow(pg, s, cx, cy, r, tilt, side, lift=0.0):
    """Eyebrow above an eye. tilt>0 = inner end lower (angry), <0 = inner end higher (sad)."""
    y = cy - r * (1.22 + lift)
    inner = cx - side * r * 0.7
    outer = cx + side * r * 0.7
    dy = tilt * r * 0.35
    pg.draw.line(s, INK, (outer, y - dy), (inner, y + dy), 8)


def _tear(pg, s, x, y, size):
    pg.draw.circle(s, TEAR, (int(x), int(y)), int(size))
    pg.draw.polygon(s, TEAR, [(x - size, y), (x + size, y), (x, y - size * 2.2)])


def _smile(pg, s, mx, my, mw, depth, width=7):
    pg.draw.arc(s, INK, (mx - mw // 2, my - depth, mw, depth * 2), math.pi, 2 * math.pi, width)


def _frown(pg, s, mx, my, mw, depth, width=7):
    pg.draw.arc(s, INK, (mx - mw // 2, my, mw, depth * 2), 0, math.pi, width)


def _open_mouth(pg, s, mx, my, mw, depth, tongue=True):
    """Big open laughing mouth: a filled D shape."""
    pts = [(mx - mw / 2, my)]
    for i in range(1, 30):
        t = math.pi * i / 30
        pts.append((mx - mw / 2 * math.cos(t), my + depth * math.sin(t)))
    pts.append((mx + mw / 2, my))
    pg.draw.polygon(s, INK, pts)
    if tongue and depth > 25:
        pg.draw.ellipse(s, TONGUE, (mx - mw * 0.22, my + depth * 0.45, mw * 0.44, depth * 0.5))


def _wavy(pg, s, mx, my, mw, amp=6, width=6, phase=0.0):
    pts = [(mx - mw / 2 + mw * i / 24, my + amp * math.sin(i / 24 * 4 * math.pi + phase)) for i in range(25)]
    pg.draw.lines(s, INK, False, pts, width)


def run_face(face):
    import pygame as pg

    # Start only the parts we need (a full pygame.init() starts a CPU-hungry mixer).
    pg.display.init()
    pg.font.init()
    pg.display.set_caption(config.ROBOT_NAME)
    # Draw on a small 800x480 canvas; SCALED lets the graphics chip stretch it.
    flags = pg.SCALED | (pg.FULLSCREEN if config.FACE_FULLSCREEN else pg.RESIZABLE)
    try:
        screen = pg.display.set_mode((800, 480), flags, vsync=0)
    except pg.error:
        screen = pg.display.set_mode((800, 480))
    pg.mouse.set_visible(not config.FACE_FULLSCREEN)
    clock = pg.time.Clock()

    hint_font = pg.font.Font(None, 32)
    big_font = pg.font.Font(None, 120)
    mid_font = pg.font.Font(None, 40)
    zzz_font = pg.font.Font(None, 60)
    q_font = pg.font.Font(None, 90)
    hint_cache = [None, None]

    look = [0.0, 0.0]
    look_target = [0.0, 0.0]
    next_look = time.time() + 2
    next_blink = time.time() + 3
    blink_start = 0
    mouth_open = 0.0

    while face.running:
        for event in pg.event.get():
            if event.type == pg.QUIT or (event.type == pg.KEYDOWN and event.key in (pg.K_ESCAPE, pg.K_q)):
                face.running = False
            elif event.type == pg.KEYDOWN and event.key == pg.K_f:
                pg.display.toggle_fullscreen()

        with face.lock:
            state, mood, countdown_until = face.state, face.mood, face.countdown_until
        if mood not in MOODS:
            mood = "happy"

        now = time.time()
        w, h = screen.get_size()
        screen.fill(BG)
        pg.draw.rect(screen, INK, (0, 0, w, h), 3)  # thin frame like the picture

        # --- where the eyes look ---
        if state == "thinking" or mood == "thinking":
            look_target = [0.7, -0.8]
        elif mood == "shy":
            look_target = [-0.5, 0.8]
        elif state == "listening" or mood == "curious":
            look_target = [0.0, 0.0]
        elif now > next_look:
            look_target = [random.uniform(-0.8, 0.8), random.uniform(-0.5, 0.5)]
            next_look = now + random.uniform(1.5, 4)
        look[0] += (look_target[0] - look[0]) * 0.15
        look[1] += (look_target[1] - look[1]) * 0.15

        # --- blinking ---
        if now > next_blink:
            blink_start, next_blink = now, now + random.uniform(2.5, 6)
        blink_t = (now - blink_start) / 0.10
        openness = abs(1 - blink_t) if blink_t <= 2 else 1.0

        r = int(h * 0.19)
        ex = int(w * 0.23)                     # eye distance from centre
        cy = int(h * 0.37 + look[1] * h * 0.03)
        dx = int(look[0] * w * 0.02)
        left = (w // 2 - ex + dx, cy)
        right = (w // 2 + ex + dx, cy)
        mx, my = w // 2, int(h * 0.70)
        mw = int(w * 0.34)

        sleeping = state == "sleeping"
        breathe = 1 + 0.04 * math.sin(now * 5) if state == "listening" else 1.0

        # --- cheeks ---
        cheek_w, cheek_h = int(w * 0.12), int(h * 0.15)
        cheek_col = CHEEK_HOT if mood in ("shy", "love", "angry", "laughing") else CHEEK
        if mood == "shy":
            cheek_w, cheek_h = int(cheek_w * 1.2), int(cheek_h * 1.15)
        for cx_ in (int(w * 0.16), int(w * 0.84)):
            pg.draw.ellipse(screen, cheek_col, (cx_ - cheek_w // 2, int(h * 0.67) - cheek_h // 2, cheek_w, cheek_h))
            if mood == "shy":  # little blush lines
                for k in (-1, 0, 1):
                    x = cx_ + k * cheek_w // 4
                    pg.draw.line(screen, (220, 70, 70), (x - 6, int(h * 0.67) + 8), (x + 6, int(h * 0.67) - 8), 3)

        # --- eyes ---
        if sleeping:
            for e in (left, right):
                _arc_eye(pg, screen, e[0], e[1], int(r * 0.8), up=False)
        elif mood == "love":
            pulse = 1 + 0.08 * math.sin(now * 6)
            for e in (left, right):
                _heart(pg, screen, e[0], e[1], r * 1.05 * pulse, HEART)
        elif mood in ("laughing", "excited"):
            bob = math.sin(now * 14) * 4 if mood == "laughing" else 0
            for e in (left, right):
                _arc_eye(pg, screen, e[0], int(e[1] + bob), int(r * 0.8), up=True)
        elif mood == "wink":
            _eye(pg, screen, *left, r, openness)
            _arc_eye(pg, screen, right[0], right[1], int(r * 0.8), up=True)
        elif mood == "sleepy":
            for e in (left, right):
                _eye(pg, screen, *e, r, min(openness, 0.35), shine=False)
        elif mood == "surprised":
            for e in (left, right):
                _eye(pg, screen, *e, r, openness, scale=1.15)
        elif mood == "curious":
            _eye(pg, screen, *left, r, openness, scale=0.85)
            _eye(pg, screen, *right, r, openness, scale=1.1)
            _brow(pg, screen, right[0], right[1], r, 0, 1, lift=0.25)
        elif mood == "confused":
            _eye(pg, screen, *left, r, openness, scale=1.05)
            _eye(pg, screen, *right, r, openness * 0.6, scale=0.8)
            _brow(pg, screen, left[0], left[1], r, -0.6, -1, lift=0.1)
            _brow(pg, screen, right[0], right[1], r, 0.6, 1)
        else:
            for e in (left, right):
                _eye(pg, screen, *e, r, openness, scale=breathe)

        # brows for sad / crying / angry
        if not sleeping:
            if mood in ("sad", "crying"):
                _brow(pg, screen, left[0], left[1], r, -1, -1)
                _brow(pg, screen, right[0], right[1], r, -1, 1)
            elif mood == "angry":
                _brow(pg, screen, left[0], left[1], r, 1.2, -1, lift=-0.1)
                _brow(pg, screen, right[0], right[1], r, 1.2, 1, lift=-0.1)

        # tears
        if mood == "crying" and not sleeping:
            for e in (left, right):
                for k in range(2):
                    t = (now * 0.9 + k * 0.5) % 1
                    _tear(pg, screen, e[0] - r * 0.45, e[1] + r * 0.8 + t * h * 0.3, 12)
        elif mood == "laughing":  # happy tears in the corners
            for e, side in ((left, -1), (right, 1)):
                _tear(pg, screen, e[0] + side * r * 1.05, e[1] + r * 0.35, 7)

        # --- mouth ---
        if state == "speaking":
            target = random.uniform(0.15, 1.0)
            mouth_open += (target - mouth_open) * 0.6
            depth = int(10 + 55 * mouth_open)
            _open_mouth(pg, screen, mx, my - 5, int(mw * 0.55), depth, tongue=depth > 40)
        elif sleeping:
            pg.draw.ellipse(screen, INK, (mx - 14, my, 28, 18), 5)
        elif state == "thinking" or mood == "thinking":
            for i in range(3):
                on = int(now * 3) % 3 == i
                pg.draw.circle(screen, INK if on else GREY, (mx - 36 + i * 36, my + 20), 10)
        elif mood == "laughing":
            _open_mouth(pg, screen, mx, my - 10, int(mw * 0.8), int(70 + 8 * math.sin(now * 14)))
        elif mood == "excited":
            _open_mouth(pg, screen, mx, my - 10, int(mw * 0.7), 60)
        elif mood in ("happy", "love", "wink"):
            _smile(pg, screen, mx, my - 10, mw, 50)
        elif mood == "shy":
            _smile(pg, screen, mx, my, int(mw * 0.4), 18, 6)
        elif mood == "sad":
            _frown(pg, screen, mx, my + 10, int(mw * 0.6), 30)
        elif mood == "crying":
            _wavy(pg, screen, mx, my + 30, int(mw * 0.6), amp=7, phase=now * 8)
        elif mood == "surprised":
            pg.draw.ellipse(screen, INK, (mx - 28, my - 5, 56, 70))
        elif mood == "curious":
            pg.draw.ellipse(screen, INK, (mx - 15, my + 10, 30, 34), 6)
        elif mood == "angry":
            _frown(pg, screen, mx, my + 20, int(mw * 0.5), 18)
        elif mood == "confused":
            _wavy(pg, screen, mx, my + 25, int(mw * 0.45), amp=6)
            img = q_font.render("?", True, INK)
            screen.blit(img, (int(w * 0.86), int(h * 0.12)))
        elif mood == "sleepy":
            pg.draw.ellipse(screen, INK, (mx - 16, my + 10, 32, 24), 5)
        elif state == "listening" or mood == "neutral":
            pg.draw.line(screen, INK, (mx - mw // 4, my + 25), (mx + mw // 4, my + 25), 7)
        else:
            _smile(pg, screen, mx, my - 10, mw, 50)

        # --- floating Zzz while asleep / sleepy ---
        if sleeping or mood == "sleepy":
            for i in range(3):
                t = (now * 0.6 + i / 3) % 1
                img = zzz_font.render("z", True, GREY)
                screen.blit(img, (int(w * 0.78 + t * 60), int(h * 0.20 - t * 80)))

        # --- sleep countdown ---
        left_s = countdown_until - now
        if left_s > 0:
            n = int(math.ceil(left_s))
            cxn, cyn = w // 2, 70
            pg.draw.circle(screen, (255, 235, 235), (cxn, cyn), 58)
            frac = max(0.0, min(1.0, left_s / getattr(face, "countdown_total", 10)))
            pg.draw.arc(screen, CHEEK_HOT, (cxn - 60, cyn - 60, 120, 120),
                        math.pi / 2, math.pi / 2 + 2 * math.pi * frac, 8)
            img = big_font.render(str(n), True, INK)
            screen.blit(img, (cxn - img.get_width() // 2, cyn - img.get_height() // 2 + 4))
            img = mid_font.render(f"Going to sleep in {n}...", True, HINT)
            screen.blit(img, ((w - img.get_width()) // 2, int(h * 0.90)))
        else:
            text = STATE_LABELS.get(state, "")
            if text:
                if hint_cache[0] != text:
                    hint_cache[:] = [text, hint_font.render(text, True, HINT)]
                img = hint_cache[1]
                screen.blit(img, ((w - img.get_width()) // 2, int(h * 0.91)))

        pg.display.flip()
        # Fewer frames when the Pi is warm/hot (less heat).
        heat = health.level()
        if heat == health.HOT:
            fps = 2
        elif heat == health.WARM:
            fps = 8
        else:
            busy = state in ("speaking", "listening") or left_s > 0 or mood in ("laughing", "crying")
            fps = 20 if busy else 10
        clock.tick(fps)

    pg.quit()
