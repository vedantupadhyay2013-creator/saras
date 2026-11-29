"""
SARAS's animated face (shown on a screen connected to the Pi).

A friendly robot face: glowing cyan LED eyes inside a dark visor, and an LED
mouth that turns into an equalizer while SARAS talks. The eyes blink, look
around and change shape with SARAS's mood.
Only a short status hint is shown at the bottom (no transcript).

Press F to toggle fullscreen, Esc or Q to quit.
"""
import math
import random
import threading
import time

from . import config, health

BG = (6, 10, 20)            # near-black navy
VISOR = (18, 30, 48)        # visor panel
VISOR_EDGE = (30, 70, 95)
EYE = (0, 225, 255)         # glowing cyan
EYE_SAD = (40, 140, 220)    # cooler, dimmer blue when sad
DIM = (0, 95, 120)
HEART = (255, 70, 70)
HINT = (70, 120, 150)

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
        self.mood = "happy"     # happy / sad / excited / love / surprised / thinking / sleepy / neutral
        self.subtitle = ""      # still stored (other code sets it) but no longer drawn
        self.running = True

    def set(self, state=None, mood=None, subtitle=None):
        with self.lock:
            if state is not None:
                self.state = state
            if mood is not None:
                self.mood = mood
            if subtitle is not None:
                self.subtitle = subtitle


def _make_glow(pygame, size, color):
    """A soft halo (made once) that goes behind each eye."""
    w, h = size
    pad = 26
    surf = pygame.Surface((w + pad * 2, h + pad * 2), pygame.SRCALPHA)
    for i in range(12, 0, -1):
        grow = i * 2
        rect = pygame.Rect(pad - grow, pad - grow, w + grow * 2, h + grow * 2)
        pygame.draw.rect(surf, (*color, 5), rect, border_radius=min(w, h) // 3 + grow)
    return surf, pad


def run_face(face):
    import pygame

    # Start only the parts we need. A full pygame.init() also starts an audio
    # mixer that keeps burning CPU in the background.
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_caption(config.ROBOT_NAME)
    # Draw on a small 800x480 canvas; SCALED lets the graphics chip stretch it
    # to fill any screen (drawing full HD with the CPU would heat the Pi).
    flags = pygame.SCALED | (pygame.FULLSCREEN if config.FACE_FULLSCREEN else pygame.RESIZABLE)
    try:
        screen = pygame.display.set_mode((800, 480), flags, vsync=0)
    except pygame.error:
        screen = pygame.display.set_mode((800, 480))
    pygame.mouse.set_visible(not config.FACE_FULLSCREEN)
    clock = pygame.time.Clock()

    hint_font = pygame.font.Font(None, 30)
    zzz_font = pygame.font.Font(None, 56)
    hint_cache = [None, None]

    w, h = screen.get_size()
    eye_w, eye_h = int(w * 0.15), int(h * 0.30)
    glow, glow_pad = _make_glow(pygame, (eye_w, eye_h), EYE)

    look = [0.0, 0.0]
    look_target = [0.0, 0.0]
    next_look = time.time() + 2
    next_blink = time.time() + 3
    blink_start = 0
    bars = [0.3] * 7  # equalizer mouth

    while face.running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key in (pygame.K_ESCAPE, pygame.K_q)):
                face.running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_f:
                pygame.display.toggle_fullscreen()

        with face.lock:
            state, mood = face.state, face.mood

        now = time.time()
        w, h = screen.get_size()
        screen.fill(BG)

        # --- visor panel ---
        visor = pygame.Rect(int(w * 0.10), int(h * 0.12), int(w * 0.80), int(h * 0.72))
        pygame.draw.rect(screen, VISOR, visor, border_radius=60)
        pygame.draw.rect(screen, VISOR_EDGE, visor, width=3, border_radius=60)

        # --- where the eyes look ---
        if state == "thinking" or mood == "thinking":
            look_target = [0.6, -0.8]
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
        blink_t = (now - blink_start) / 0.12
        openness = abs(1 - blink_t) if blink_t <= 2 else 1.0  # 1 -> 0 -> 1 = one blink

        ew, eh_full = eye_w, eye_h
        if mood == "surprised":
            ew, eh_full = int(ew * 1.15), int(eh_full * 1.15)
        if state == "listening":  # eyes gently "breathe" while listening
            eh_full = int(eh_full * (1 + 0.05 * math.sin(now * 6)))
        eye_color = EYE_SAD if mood == "sad" else EYE
        cy = int(h * 0.40 + look[1] * h * 0.04)
        gap = w * 0.18

        # --- eyes ---
        for side in (-1, 1):
            cx = int(w / 2 + side * gap + look[0] * w * 0.03)

            if mood == "love":
                _heart(screen, cx, cy, ew * 0.6, HEART)
                continue

            if state == "sleeping":
                pygame.draw.line(screen, DIM, (cx - ew // 2, cy + 10), (cx + ew // 2, cy + 10), 8)
                continue

            if mood == "excited":
                # happy chevrons  ^ ^
                pts = [(cx - ew // 2, cy + ew // 4), (cx, cy - ew // 4), (cx + ew // 2, cy + ew // 4)]
                pygame.draw.lines(screen, eye_color, False, pts, 14)
                continue

            eh = max(8, int(eh_full * openness))
            rect = pygame.Rect(cx - ew // 2, cy - eh // 2, ew, eh)
            if openness > 0.6 and mood not in ("sad", "sleepy", "surprised"):
                screen.blit(glow, (rect.x - glow_pad, cy - eye_h // 2 - glow_pad))
            pygame.draw.rect(screen, eye_color, rect, border_radius=min(ew, eh) // 3)

            if mood == "happy" and state == "idle" and openness > 0.6:
                # friendly squint: lower edge curved up
                pygame.draw.ellipse(screen, VISOR, (rect.x - 12, rect.bottom - eh * 0.28, ew + 24, eh * 0.7))
            elif mood == "sleepy":
                pygame.draw.rect(screen, VISOR, (rect.x - 6, rect.y - 6, ew + 12, int(eh * 0.55) + 6))
            elif mood == "sad":
                # eyelid lower on the outside edge
                low, high = rect.top + eh * 0.45, rect.top - 6
                pts = [(rect.left - 6, low if side == -1 else high), (rect.right + 6, high if side == -1 else low),
                       (rect.right + 6, rect.top - 40), (rect.left - 6, rect.top - 40)]
                pygame.draw.polygon(screen, VISOR, pts)

        # --- mouth ---
        mx, my = w // 2, int(h * 0.70)
        mw = int(w * 0.18)
        if state == "speaking":
            # LED equalizer
            n = len(bars)
            bw = int(mw * 1.3) // n
            for i in range(n):
                target = random.uniform(0.2, 1.0) * (1 - abs(i - n // 2) / n)
                bars[i] += (target - bars[i]) * 0.5
                bh = int(10 + 60 * bars[i])
                x = mx - (bw * n) // 2 + i * bw
                pygame.draw.rect(screen, EYE, (x + 3, my - bh // 2, bw - 6, bh), border_radius=4)
        elif state == "thinking" or mood == "thinking":
            for i in range(3):  # loading dots
                on = int(now * 3) % 3 == i
                pygame.draw.circle(screen, EYE if on else DIM, (mx - 30 + i * 30, my), 8)
        elif mood == "excited" or mood == "love":
            pygame.draw.arc(screen, EYE, (mx - mw // 2, my - 40, mw, 60), math.pi, 2 * math.pi, 8)
        elif mood == "sad":
            pygame.draw.arc(screen, EYE_SAD, (mx - mw // 3, my, int(mw * 0.66), 36), 0, math.pi, 6)
        elif mood == "surprised":
            pygame.draw.circle(screen, EYE, (mx, my), 18, 6)
        elif state == "sleeping":
            pygame.draw.line(screen, DIM, (mx - 16, my), (mx + 16, my), 6)
        elif mood == "neutral" or state == "listening":
            pygame.draw.line(screen, DIM, (mx - mw // 3, my), (mx + mw // 3, my), 6)
        else:
            pygame.draw.arc(screen, DIM, (mx - mw // 3, my - 28, int(mw * 0.66), 40), math.pi, 2 * math.pi, 6)

        # --- floating Zzz while asleep ---
        if state == "sleeping":
            for i in range(3):
                t = (now * 0.6 + i / 3) % 1
                img = zzz_font.render("z", True, DIM)
                screen.blit(img, (int(w * 0.68 + t * 60), int(h * 0.28 - t * 80)))

        # --- small status hint (no transcript) ---
        text = STATE_LABELS.get(state, "")
        if text:
            if hint_cache[0] != text:
                hint_cache[:] = [text, hint_font.render(text, True, HINT)]
            img = hint_cache[1]
            screen.blit(img, ((w - img.get_width()) // 2, int(h * 0.90)))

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
