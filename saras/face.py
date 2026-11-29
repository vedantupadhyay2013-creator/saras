"""
SARAS's animated face (shown on a screen connected to the Pi).

Big robot eyes that blink, look around and change with SARAS's mood.
A mouth moves while SARAS talks, and subtitles show what was said.

Press F to toggle fullscreen, Esc or Q to quit.
"""
import math
import random
import shutil
import subprocess
import threading
import time

from . import config, health

BG = (8, 10, 20)
EYE = (0, 220, 255)
DIM = (0, 90, 110)
TEXT = (230, 240, 255)
PINK = (255, 80, 140)

STATE_LABELS = {
    "idle": f'Say "Hey {config.ROBOT_NAME}"',
    "listening": "Listening...",
    "thinking": "Thinking...",
    "speaking": "",
    "sleeping": "Zzz...",
}


class FaceState:
    """Shared between the robot brain thread and the face drawing loop."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"     # idle / listening / thinking / speaking / sleeping
        self.mood = "happy"     # happy / sad / excited / love / surprised / thinking / sleepy / neutral
        self.subtitle = ""
        self.running = True

    def set(self, state=None, mood=None, subtitle=None):
        with self.lock:
            if state is not None:
                self.state = state
            if mood is not None:
                self.mood = mood
            if subtitle is not None:
                self.subtitle = subtitle


def _font_file(family):
    """Find a font file that can draw Hindi (Devanagari) letters."""
    if not shutil.which("fc-match"):
        return None
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", family], capture_output=True, text=True, timeout=3)
        return out.stdout.strip() or None
    except Exception:
        return None


def run_face(face):
    import pygame

    # Start only the parts we need. A full pygame.init() also starts an audio
    # mixer that keeps burning CPU in the background (SARAS plays sound with aplay).
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_caption(config.ROBOT_NAME)
    # We always draw on a small 800x480 canvas; SCALED lets the graphics chip
    # stretch it to fill any screen. Drawing full HD pixels with the CPU
    # would make the Pi hot.
    flags = pygame.SCALED | (pygame.FULLSCREEN if config.FACE_FULLSCREEN else pygame.RESIZABLE)
    try:
        screen = pygame.display.set_mode((800, 480), flags, vsync=0)
    except pygame.error:
        screen = pygame.display.set_mode((800, 480))
    pygame.mouse.set_visible(not config.FACE_FULLSCREEN)
    clock = pygame.time.Clock()

    font_path = _font_file("Noto Sans Devanagari:style=Regular")
    fonts = {}

    def font(size, hindi):
        key = (size, hindi)
        if key not in fonts:
            f = pygame.font.Font(font_path if hindi and font_path else None, size)
            if hindi and hasattr(f, "set_script"):
                try:
                    f.set_script("Deva")  # correct joining of Hindi letters (pygame-ce)
                except Exception:
                    pass
            fonts[key] = f
        return fonts[key]

    text_cache = [None, []]
    look = [0.0, 0.0]
    look_target = [0.0, 0.0]
    next_look = time.time() + 2
    next_blink = time.time() + 3
    blink_start = 0

    while face.running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key in (pygame.K_ESCAPE, pygame.K_q)):
                face.running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_f:
                pygame.display.toggle_fullscreen()

        with face.lock:
            state, mood, subtitle = face.state, face.mood, face.subtitle

        now = time.time()
        w, h = screen.get_size()
        screen.fill(BG)

        # --- where the eyes look ---
        if state == "thinking" or mood == "thinking":
            look_target = [0.5, -0.7]
        elif state == "listening":
            look_target = [0.0, 0.0]
        elif now > next_look:
            look_target = [random.uniform(-0.8, 0.8), random.uniform(-0.5, 0.5)]
            next_look = now + random.uniform(1.5, 4)
        look[0] += (look_target[0] - look[0]) * 0.12
        look[1] += (look_target[1] - look[1]) * 0.12

        # --- blinking ---
        if now > next_blink:
            blink_start, next_blink = now, now + random.uniform(2.5, 6)
        blink_t = (now - blink_start) / 0.15
        openness = abs(1 - blink_t) if blink_t <= 2 else 1.0  # 1 -> 0 -> 1 = one blink
        if state == "sleeping" or mood == "sleepy":
            openness = min(openness, 0.15 if state == "sleeping" else 0.4)

        eye_w, eye_h = int(w * 0.18), int(h * 0.38)
        if mood == "surprised":
            eye_w, eye_h = int(eye_w * 1.15), int(eye_h * 1.15)
        if state == "listening":  # gentle "breathing" glow while listening
            eye_h = int(eye_h * (1 + 0.05 * math.sin(now * 6)))
        cy = int(h * 0.40 + look[1] * h * 0.05)
        for side in (-1, 1):
            cx = int(w / 2 + side * w * 0.2 + look[0] * w * 0.04)
            if mood == "love":
                _heart(screen, cx, cy, eye_w * 0.55, PINK)
                continue
            eh = max(6, int(eye_h * openness))
            rect = pygame.Rect(cx - eye_w // 2, cy - eh // 2, eye_w, eh)
            pygame.draw.rect(screen, EYE, rect, border_radius=min(eye_w, eh) // 3)
            if mood in ("happy", "excited") and openness > 0.5:
                # happy eyes: cut the bottom with a curve ^ ^
                pygame.draw.ellipse(screen, BG, (rect.x - 10, rect.bottom - eh * 0.35, eye_w + 20, eh * 0.8))
            elif mood == "sad":
                # sad eyes: slanted eyelids
                low = rect.top + eh * 0.45
                high = rect.top - 5
                # sad = eyelid lower on the OUTSIDE edge of each eye (the other way round looks angry)
                pts = [(rect.left - 5, low if side == -1 else high), (rect.right + 5, high if side == -1 else low),
                       (rect.right + 5, rect.top - 30), (rect.left - 5, rect.top - 30)]
                pygame.draw.polygon(screen, BG, pts)

        # --- mouth ---
        mouth_y = int(h * 0.72)
        mw = int(w * 0.16)
        if state == "speaking":
            open_h = int(8 + 22 * abs(math.sin(now * 14)) * random.uniform(0.6, 1))
            pygame.draw.rect(screen, EYE, (w // 2 - mw // 2, mouth_y - open_h // 2, mw, open_h), border_radius=10)
        elif mood == "sad":
            pygame.draw.arc(screen, DIM, (w // 2 - mw // 2, mouth_y, mw, 40), 0, math.pi, 5)
        elif mood == "surprised":
            pygame.draw.circle(screen, DIM, (w // 2, mouth_y), 16, 5)
        elif state == "thinking":
            for i in range(3):  # "..." dots
                on = int(now * 3) % 3 >= i
                pygame.draw.circle(screen, EYE if on else DIM, (w // 2 - 30 + i * 30, mouth_y), 8)
        else:
            pygame.draw.arc(screen, DIM, (w // 2 - mw // 2, mouth_y - 30, mw, 40), math.pi, 2 * math.pi, 5)

        # --- subtitle / status text ---
        text = subtitle or STATE_LABELS.get(state, "")
        if text:
            if text_cache[0] != text:  # only build the text image when it changes
                hindi = any(0x0900 <= ord(ch) <= 0x097F for ch in text)
                text_cache[:] = [text, _render_wrapped(text, font(max(20, h // 18), hindi), w)]
            for img, y in text_cache[1]:
                screen.blit(img, ((w - img.get_width()) // 2, int(h * 0.84) + y))

        pygame.display.flip()
        # Frames per second: smooth while talking, calm when idle, and much
        # lower when the Pi is warm/hot (fewer frames = less heat).
        heat = health.level()
        if heat == health.HOT:
            fps = 2
        elif heat == health.WARM:
            fps = 8
        else:
            fps = 20 if state in ("speaking", "listening") else 10
        clock.tick(fps)

    pygame.quit()


def _heart(screen, cx, cy, size, color):
    import pygame
    pts = []
    for i in range(60):
        t = i / 60 * 2 * math.pi
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * size / 16, cy - y * size / 16))
    pygame.draw.polygon(screen, color, pts)


def _render_wrapped(text, font, width):
    """Turn text into at most 2 lines of images that fit the screen width."""
    words, lines, line = text.split(), [], ""
    for word in words:
        test = f"{line} {word}".strip()
        if font.size(test)[0] > width * 0.9 and line:
            lines.append(line)
            line = word
        else:
            line = test
    lines.append(line)
    return [(font.render(ln, True, TEXT), i * font.get_linesize()) for i, ln in enumerate(lines[-2:])]
