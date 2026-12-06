"""
SARAS - the talking robot.  Start it with:   python -m saras.main

How one conversation works:
  1. Wait for "Hey SARAS"            (wakeword.py, offline)
  2. Record until the user stops      (audio.py)
  3. Speech -> text                   (stt.py,   Groq -> Gemini -> Vosk)
  3b. Meanwhile the webcam takes one photo to see who is talking  (camera.py)
  4. Quick commands? (music, timer, "what do you see")  (intents.py, skills.py)
     Otherwise ask the AI              (brain.py, Groq -> Gemini)
  5. Speak each sentence as soon as it arrives   (tts.py, Piper)
  6. Listen a few more seconds for a follow-up question
"""
import argparse
import os
import signal
import queue
import re
import sys
import threading
import time
import traceback
from collections import deque

from . import config, health
from .brain import Brain, ReplyParser
from .face import FaceState
from .intents import is_hindi, match_music_command, match_skill, offline_answer, offline_sorry
from .memory import Memory
from .music import MusicPlayer
from . import skills
from .stt import SpeechToText
from .tts import Speaker

CONFIRM = {
    "play": ("Okay, playing {q}!", "ठीक है, {q} चला रहा हूँ!"),
    "stop": ("Okay, stopping the music.", "ठीक है, गाना बंद कर दिया।"),
    "pause": ("Paused.", "रोक दिया।"),
    "resume": ("Resuming.", "फिर से चला रहा हूँ।"),
    "next": ("Next song!", "अगला गाना!"),
    "volume_up": ("Louder!", "आवाज़ बढ़ा दी।"),
    "volume_down": ("A bit softer.", "आवाज़ कम कर दी।"),
}
MOODS = {"happy", "sad", "excited", "love", "surprised", "thinking", "sleepy", "neutral",
         "crying", "laughing", "curious", "angry", "shy", "wink", "confused"}
# Saying one of these ends the chat (SARAS goes back to waiting for "Hey")
BYE_RE = re.compile(r"^(ok(ay)?[ ,]+)?(bye|bye bye|goodbye|good night|go to sleep|sleep now|that'?s all|stop listening|बाय|बाय बाय|सो जाओ|अलविदा|बस इतना ही)([ ,]+(saras|सरस))?[\s.!।]*$", re.I)
# Things speech-to-text invents from background noise (ignored)
JUNK_TEXT = {"you", "thank you for watching", "thanks for watching", "please subscribe", "subtitles by",
             "music", "applause", "uh", "um", "hmm", "ah", "oh", "the", "a", "so", "okay okay"}
# "Stop talking" words: SARAS just goes quiet
QUIET_RE = re.compile(r"^(ok(ay)? )?(stop|wait|enough|quiet|be quiet|shut up|stop talking|hold on|ruko|bas|chup|"
                      r"रुको|बस|चुप|चुप हो जाओ|बस करो|रुक जाओ|ठीक है बस)( (it|please|saras|सरस))?[.!।]*$", re.I)


def make_clients():
    groq_client = gemini_client = None
    if config.GROQ_API_KEY:
        from groq import Groq
        groq_client = Groq(api_key=config.GROQ_API_KEY, timeout=10, max_retries=0)
    if config.GEMINI_API_KEY:
        from google import genai
        gemini_client = genai.Client(api_key=config.GEMINI_API_KEY)
    if not groq_client and not gemini_client:
        print("WARNING: No GROQ_API_KEY or GEMINI_API_KEY in .env - SARAS can only do offline things.")
    return groq_client, gemini_client


class Saras:
    def __init__(self, face, text_mode=False, wake_mode=config.WAKE_MODE):
        self.face = face
        self.text_mode = text_mode
        self.wake_mode = wake_mode
        groq_client, gemini_client = make_clients()

        self.vosk_model = self.vosk_model_hi = None
        if not text_mode:
            from .wakeword import load_vosk_models
            self.vosk_model, self.vosk_model_hi = load_vosk_models()
            if self.wake_mode == "vosk" and not (self.vosk_model or self.vosk_model_hi):
                print("[wake] Falling back to Enter-key mode.")
                self.wake_mode = "enter"

        self.memory = Memory()
        self.brain = Brain(self.memory, groq_client, gemini_client)
        self.stt = SpeechToText(groq_client, gemini_client, self.vosk_model)
        self.music = MusicPlayer()
        self.speaker = Speaker(on_start=lambda: self.face.set(state="speaking"),
                               on_end=lambda: self.face.set(state="idle"))
        self.mic = None
        if not text_mode:
            from .audio import Microphone
            self.mic = Microphone()

        self.timers = skills.Timers()
        from . import motors
        from . import gamepad; gamepad.start()
        motors.init()  # set the wheel pins to "off" right away (no twitching)
        self.camera = self.faces = None
        self.photo = None          # latest webcam photo
        self.photo_time = 0.0
        self.last_seen = {}        # name -> last time SARAS greeted them
        self.interrupted = threading.Event()  # user talked over SARAS
        self.interrupt_audio = None           # the first words they said
        from .audio import EchoModel
        self.room = EchoModel()               # learned: speaker delay + how much of it the mic hears
        self._watch_stop = None
        if config.CAMERA_ENABLED:
            try:
                from .camera import Camera, FaceBook
                self.camera = Camera()
                self.faces = FaceBook()
            except Exception as e:
                print(f"[camera] Camera features off: {e}")

    # ------------------------------------------------------------------ talking
    def say(self, text):
        print(f"{config.ROBOT_NAME}: {text}")
        self.face.set(subtitle=text)
        self.begin_talking()
        self.speaker.say(text)
        self.speaker.end_reply()
        self.finish_talking()

    # ------------------------------------------------------- interrupting SARAS
    def can_be_interrupted(self):
        return bool(config.BARGE_IN and self.mic and not self.mic.muted)

    def begin_talking(self):
        """Start watching the mic, so the user can talk over SARAS."""
        if self.interrupted.is_set() or not self.can_be_interrupted() or self._watch_stop:
            return
        self._watch_stop = threading.Event()
        threading.Thread(target=self._watch_for_interrupt, args=(self._watch_stop,), daemon=True).start()

    def finish_talking(self):
        """Wait until SARAS stops talking (or is interrupted). Returns True if interrupted."""
        while not self.speaker.wait(0.05):
            if self.interrupted.is_set():
                self.speaker.stop()
                self.speaker.wait(2)
                break
        if self._watch_stop:
            self._watch_stop.set()
            self._watch_stop = None
        return self.interrupted.is_set()

    def _watch_for_interrupt(self, stop):
        """Runs while SARAS talks: if the user talks clearly louder than
        SARAS's own echo, SARAS stops and listens."""
        from .audio import BargeInDetector
        detector = None
        recent = deque(maxlen=15)  # last ~0.5 s, so the start of their words isn't lost
        loud, spoke = 0, False
        while not stop.is_set():
            try:
                chunk = self.mic.read(timeout=0.1)
            except queue.Empty:
                continue
            if not self.speaker.talking:
                detector = None
                level = self.mic.loudness(chunk)
                if spoke:  # gap between sentences: just learn the room's noise
                    if level < self.mic.noise_level * 2:
                        self.mic.track_noise(chunk)
                    continue
                # SARAS is still thinking: if the user keeps talking, stop and listen to the rest
                recent.append(chunk)
                if level > max(self.mic.noise_level * 3, 600):
                    loud += 1
                else:
                    loud = 0
                    self.mic.track_noise(chunk)
                if loud >= 6:
                    print("[barge-in] You kept talking - SARAS listens to the rest")
                    self.interrupt_audio = list(recent)
                    self.interrupted.set()
                    self.speaker.stop()
                    self.face.set(state="listening", subtitle="")
                    return
                continue
            spoke = True
            if detector is None:
                detector = BargeInDetector(self.mic.noise_level, self.speaker, self.room)
            if detector.feed(chunk, self.mic.loudness(chunk)):
                print("[barge-in] You started talking - SARAS stops and listens")
                self.interrupt_audio = list(detector.recent)
                self.interrupted.set()
                self.speaker.stop()
                self.face.set(state="listening", subtitle="")
                return

    def respond(self, user_text):
        """Answer one thing the user said."""
        hindi = is_hindi(user_text)
        self.last_hindi = hindi
        self.interrupted.clear()
        self.interrupt_audio = None

        # 0) "Stop / chup / bas" = just be quiet (or stop the music if it was playing)
        if QUIET_RE.match(user_text.strip()):
            from . import motors
            if motors.is_moving():  # "stop" / "ruko" / "bas" also stops the wheels
                motors.stop()
                print("[motor] STOP (voice)")
            if self.music._ducked:
                self.music.stop()
                self.music._ducked = False
            self.face.set(mood="happy")
            self.say("ठीक है।" if hindi else "Okay.")
            return

        # 1) Instant skills (camera, timers, voice volume) - no AI round-trip
        skill = match_skill(user_text)
        if skill:
            self.do_skill(*skill, hindi=hindi)
            return

        # 2) Instant music commands
        quick = match_music_command(user_text)
        if quick:
            command, query = quick
            self.face.set(mood="excited" if command == "play" else "happy")
            self.say(CONFIRM[command][1 if hindi else 0].format(q=query or ""))
            if command == "play":
                self.music.play(query)
            else:
                self.music.do(command)
            return

        # 3) Ask the AI, speaking sentence by sentence while it streams
        later = self.speak_stream(self.brain.stream_reply(user_text))
        if later is None:
            if self.brain.last_error == "busy":
                # Free plan limit reached for a moment - it resets within a minute
                self.face.set(mood="thinking")
                self.say("मैं बहुत तेज़ सोच रहा था, थोड़ा सांस लेने दो! कुछ सेकंड बाद फिर पूछो।" if hindi
                         else "Phew, my brain needs a short break! Please ask me again in a few seconds.")
                return
            # AI unreachable -> offline answers
            answer = offline_answer(user_text) or offline_sorry(user_text)
            self.face.set(mood="sad" if answer == offline_sorry(user_text) else "happy")
            self.say(answer)
            return
        self.brain.camera_note = ""  # only greet once per conversation

        # 4) Things the AI asked for that happen after it finished talking
        for kind, value in later:
            try:
                self.do_action(kind, value, hindi)
            except Exception:
                traceback.print_exc()

    def speak_stream(self, pieces):
        """Speak an AI answer while it streams in. Handles instant tags (mood,
        memory) right away and returns the other tags to run afterwards.
        Returns None if the AI said nothing at all."""
        parser = ReplyParser()
        spoken, later = [], []
        t0 = time.time()

        def handle(sentences, actions):
            for kind, value in actions:
                if kind == "MOOD" and value.lower() in MOODS:
                    self.face.set(mood=value.lower())
                elif kind == "REMEMBER":
                    self.memory.add(value)
                elif kind == "FORGET":
                    self.memory.forget(value)
                else:
                    later.append((kind, value))
            for sentence in sentences:
                if not spoken and config.DEBUG:
                    print(f"[time] first sentence after {time.time() - t0:.2f}s")
                spoken.append(sentence)
                self.face.set(subtitle=" ".join(spoken))
                self.speaker.say(sentence)

        got_anything = False
        self.begin_talking()
        for piece in pieces:
            got_anything = True
            if self.interrupted.is_set():
                break  # user talked over SARAS: stop reading the answer
            handle(*parser.feed(piece))
        if not self.interrupted.is_set():
            handle(*parser.finish())
        if not got_anything:
            self.finish_talking()
            return None
        if spoken:
            print(f"{config.ROBOT_NAME}: {' '.join(spoken)}")
        self.speaker.end_reply()
        if self.finish_talking():
            return []  # interrupted: skip music/weather/etc. the answer asked for
        return later

    # ------------------------------------------------------------------- skills
    def do_action(self, kind, value, hindi):
        """Run a tag the AI put in its answer, e.g. [WEATHER: Delhi]."""
        if kind == "PLAY":
            self.music.play(value)
        elif kind == "MUSIC":
            self.music.do(value)
        elif kind == "VOLUME":
            skills.change_speaker_volume(15 if "up" in value.lower() else -15)
        elif kind == "WEATHER":
            self.face.set(mood="thinking")
            self.say(skills.weather(value, hindi))
            self.face.set(mood="happy")
        elif kind == "TIMER":
            if value.strip().lower() in ("cancel", "stop", "off"):
                self.do_skill("cancel_timer", None, hindi)
            else:
                duration, _, label = value.partition("|")
                seconds = skills.parse_duration(duration)
                if seconds:
                    self.do_skill("timer", (seconds, label.strip()), hindi, quiet=True)
        elif kind == "LOOK":
            self.do_skill("look", value, hindi)
        elif kind == "LEARN_FACE":
            self.learn_face(value, hindi)
        elif kind == "FORGET_FACE":
            if self.faces and self.faces.ok and self.faces.forget(value):
                print(f"[faces] Forgot {value}")
        elif kind == "SYSTEM":
            self.system_command(value.strip().lower(), hindi)

    def system_command(self, what, hindi):
        """SARAS controls its own Pi: shutdown, reboot, restart itself, status."""
        import subprocess
        from . import motors
        if what in ("status", "health", "info"):
            temp = health.guard.temp if health.guard else None
            try:
                up = int(float(open("/proc/uptime").read().split()[0]) // 60)
            except Exception:
                up = None
            try:
                ip = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.split()[0]
            except Exception:
                ip = ""
            parts = []
            if temp:
                parts.append(f"my brain is at {temp:.0f} degrees")
            if up is not None:
                parts.append(f"I've been awake for {up // 60} hours {up % 60} minutes")
            if ip:
                parts.append(f"my address is {ip}")
            self.say(("All good! " + ", ".join(parts) + ".") if parts else "I'm feeling fine!")
            return
        if what in ("restart", "restart yourself", "restart program"):
            print("[system] Restarting SARAS program")
            motors.cleanup()
            self.speaker.wait(5)
            os.execv(sys.executable, [sys.executable, "-m", "saras.main", *sys.argv[1:]])
        if what in ("shutdown", "shut down", "poweroff", "power off", "reboot"):
            if not config.ALLOW_POWER_COMMANDS:
                self.say("मुझे यह करने की अनुमति नहीं है।" if hindi else "Sorry, I'm not allowed to do that.")
                return
            cmd = ["sudo", "-n", "reboot"] if what == "reboot" else ["sudo", "-n", "shutdown", "-h", "now"]
            print(f"[system] Running: {' '.join(cmd)}")
            motors.cleanup()
            self.speaker.wait(5)
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                print(f"[system] Failed: {result.stderr.strip()}")
                self.say("मैं खुद को बंद नहीं कर पाया।" if hindi else "Hmm, I couldn't do that. I need sudo permission.")

    def do_skill(self, skill, value, hindi=False, quiet=False):
        """Execute an instant SARAS skill."""

        if skill == "motor":
            if not skills.motor_command(value):
                from .motors import last_error
                print(f"[motor] Could not move: {last_error()}")
                self.face.set(mood="sad")
                self.say("मेरे पहिये काम नहीं कर रहे।" if hindi else "Sorry, my wheels aren't working.")
                return
            messages = {
                "forward": ("आगे चल रहा हूँ!", "Moving forward!"),
                "backward": ("पीछे जा रहा हूँ!", "Moving back!"),
                "left": ("बाएँ मुड़ रहा हूँ!", "Turning left!"),
                "right": ("दाएँ मुड़ रहा हूँ!", "Turning right!"),
                "stop": ("रुक गया!", "Stopped!"),
            }
            self.face.set(mood="excited" if value != "stop" else "happy")
            self.say(messages[value][0 if hindi else 1])

        elif skill == "timer":
            seconds, label = value
            self.timers.add(seconds, label)
            if not quiet:
                self.face.set(mood="happy")
                self.say(
                    f"ठीक है, {skills.say_duration(seconds, True)} का टाइमर लगा दिया।"
                    if hindi
                    else f"Okay, timer set for {skills.say_duration(seconds)}."
                )

        elif skill == "cancel_timer":
            n = self.timers.cancel_all()
            self.say(
                ("टाइमर बंद कर दिया।" if hindi else "Okay, timer cancelled.")
                if n else
                ("कोई टाइमर नहीं चल रहा।" if hindi else "There's no timer running.")
            )

        elif skill == "voice_volume":
            skills.change_speaker_volume(value)
            louder = value > 0
            self.say(
                (
                    "ठीक है, अब ज़ोर से बोलूँगा!"
                    if louder else "ठीक है, धीरे बोलूँगा।"
                )
                if hindi
                else (
                    "Okay, is this better?"
                    if louder else "Okay, I'll speak softer."
                )
            )

        elif skill == "look":
            self.look_and_answer(value, hindi)

    def take_photo(self, max_age=0.0):
        """Get a webcam photo (reuse the last one if it's newer than max_age s)."""
        if not self.camera:
            return None
        if self.photo is not None and time.time() - self.photo_time <= max_age:
            return self.photo
        photo = self.camera.capture()
        if photo is not None:
            self.photo, self.photo_time = photo, time.time()
        return photo

    def look_and_answer(self, question, hindi):
        if not self.camera:
            self.say("मेरे पास कैमरा नहीं है।" if hindi else "Sorry, I don't have a camera connected.")
            return
        self.face.set(state="thinking", mood="thinking")
        photo = self.take_photo(max_age=1.0)
        if photo is None:
            self.face.set(mood="sad")
            self.say("मेरा कैमरा काम नहीं कर रहा।" if hindi else "Hmm, my camera isn't working.")
            return
        from .camera import to_jpeg
        if self.speak_stream(self.brain.stream_vision(question, to_jpeg(photo))) is None:
            self.face.set(mood="sad")
            self.say("माफ़ करना, अभी मैं ठीक से देख नहीं पा रहा।" if hindi
                     else "Sorry, I can't see properly right now. My eyes need the internet!")

    def learn_face(self, name, hindi):
        if not (self.faces and self.faces.ok):
            self.say("मेरे पास कैमरा नहीं है।" if hindi else "Sorry, I can't remember faces without my camera.")
            return
        for attempt in range(3):  # try a few photos in case of blinking/moving
            if self.faces.learn(name, self.take_photo()):
                self.face.set(mood="love")
                self.last_seen[name.strip().title()] = time.time()
                self.brain.person = name.strip().title()
                self.memory.add(f"{name.strip().title()} is a person I know (I learned their face)")
                self.say(f"हो गया! अब मैं {name} को पहचान लूँगा।" if hindi else f"Got it! I'll remember your face, {name}.")
                return
            time.sleep(0.3)
        self.face.set(mood="sad")
        self.say("मुझे चेहरा ठीक से नहीं दिखा, कैमरे के सामने आओ।" if hindi
                 else "I couldn't see your face clearly. Please look at my camera and ask again.")

    def look_around(self):
        """Runs in the background right after the wake word: take one photo
        and tell the AI who is standing in front of SARAS."""
        if not (self.faces and self.faces.ok):
            return
        try:
            name, score = self.faces.identify(self.take_photo())
        except Exception as e:
            print(f"[camera] {e}")
            return
        if config.DEBUG:
            print(f"[camera] sees: {name!r} (similarity {score:.2f})")
        if name:
            self.brain.person = name
            fresh = time.time() - self.last_seen.get(name, 0) > 30 * 60
            self.last_seen[name] = time.time()
            self.brain.camera_note = (f"Your camera recognises {name} in front of you."
                                      + (f" Greet {name} by name." if fresh else ""))
        elif name == "":
            self.brain.camera_note = ("Your camera sees a person you don't know yet. If it fits, you may ask "
                                      "their name and offer to remember their face.")
        else:
            self.brain.camera_note = ""

    def announce_timers(self):
        """Say "time's up" for finished timers. Returns True if it did."""
        due = self.timers.pop_due()
        if not due:
            return False
        if self.mic:
            self.mic.muted = True
        from .audio import beep
        for label in due:
            self.face.set(state="speaking", mood="surprised")
            for _ in range(3):
                beep(1200, 150)
                time.sleep(0.1)
            self.say(f"Time's up! {label}".strip() + ("!" if label else ""))
        self.face.set(mood="happy")
        if self.mic:
            self.mic.muted = False
            self.after_speaking()
        return True

    def safe_respond(self, text):
        """respond(), but a bug or network problem never crashes SARAS."""
        try:
            self.respond(text)
        except Exception:
            traceback.print_exc()
            self.speaker.stop()
            self.speaker.wait()
            self.face.set(state="idle", mood="sad")
            self.say("Oops, something went wrong in my circuits. Please ask again!")

    # ---------------------------------------------------------------- listening
    def listen(self, start_timeout):
        """Record the user and turn it into text. Returns '' if nothing heard."""
        self.face.set(state="listening", subtitle="")
        initial, self.interrupt_audio = self.interrupt_audio, None
        pcm = self.mic.record_utterance(start_timeout=start_timeout, initial=initial)
        if pcm is None:
            return ""
        self.face.set(state="thinking")
        t0 = time.time()
        text, source = self.stt.transcribe(pcm)
        if config.DEBUG:
            print(f"[time] speech-to-text ({source}) took {time.time() - t0:.2f}s")
        # The name is not part of the question: "Saras, what is..." -> "what is..."
        text = re.sub(r"^\s*(hey\s+|हे\s+)?(saras|sarus|sarah'?s|cyrus|सरस|सारस)\b[\s,.!?।]*", "", text or "", flags=re.I)
        # Speech-to-text "hears" these in background noise. Treat them as silence.
        junk = "".join(c for c in (text or "").lower() if c not in ".,!?।()[]-'♪").strip()
        if not junk or junk in JUNK_TEXT or len(junk) < 2:
            if text and config.DEBUG:
                print(f"[listen] ignored noise: {text!r}")
            return ""
        return text

    def wait_for_wake_word(self):
        self.face.set(state="idle", subtitle="")
        if self.wake_mode == "enter":
            input(f"\n[Press Enter and talk to {config.ROBOT_NAME}] ")
            return True
        if not hasattr(self, "detector"):
            from .wakeword import WakeWordDetector
            self.detector = WakeWordDetector(self.vosk_model, self.vosk_model_hi)
        detector = self.detector
        print(f'\n[Say "Hey {config.ROBOT_NAME}"]')
        self.mic.clear()
        detector.reset()

        # Power saver: the speech recognizers only run when there is a sound
        # louder than the room's background noise. In a quiet room the CPU
        # rests (= cooler Pi). We keep the last 0.5 s of audio so the start
        # of "Saras" is never cut off.
        recent = deque(maxlen=16)
        loud_flags = deque(maxlen=5)
        active_until = 0.0
        last_fresh = time.time()
        while self.face.running:
            try:
                chunk = self.mic.read(timeout=0.5)
            except Exception:
                continue
            if self.timers.due:
                self.announce_timers()
                detector.reset()
                continue
            # The recognizers run in the background and can finish a moment
            # after the sound ended, so check every time (not only while loud).
            if detector.heard():
                return True
            now = time.time()
            loud_flags.append(self.mic.loudness(chunk) > max(self.mic.noise_level * 1.8, 150))
            # Speech = sound lasting ~0.1 s or more (3 of the last 5 chunks).
            # Short clicks/taps don't wake the recognizers.
            if sum(loud_flags) >= 3:
                if now > active_until:  # sound just started: send the buffered audio first
                    for old in recent:
                        detector.process(old)
                active_until = now + 1.5
            if now <= active_until:
                if detector.process(chunk):
                    return True
                if now - last_fresh > 10:  # nonstop noise (busy classroom): start fresh every 10 s
                    detector.end_of_sound()
                    last_fresh = now
            else:
                if active_until:  # sound just ended
                    detector.end_of_sound()
                    active_until = 0.0
                last_fresh = now
                self.mic.track_noise(chunk)
            recent.append(chunk)
        return False

    def sleep_countdown(self):
        return ""  # sleep countdown turned off
        """Nobody spoke: warn, show a countdown, and keep listening.
        Returns what the user said, or '' if SARAS should go to sleep."""
        hindi = getattr(self, "last_hindi", False)
        secs = config.SLEEP_COUNTDOWN_SECONDS
        self.interrupted.clear()  # mic stays on: talk over the warning and SARAS stops and listens
        self.face.set(mood="sleepy")
        self.say(f"अगर आप कुछ नहीं बोले, तो मैं {secs:g} सेकंड में सो जाऊँगा।" if hindi
                 else f"I'll go to sleep in {secs:g} seconds if you don't say anything.")
        self.face.set(mood="happy")
        if self.interrupted.is_set():  # they started talking during the warning
            self.interrupted.clear()
            text = self.listen(start_timeout=4.0)
            if text:
                return text
        else:
            self.after_speaking()
            time.sleep(0.3)   # let the last echo of SARAS's voice die away
            self.mic.clear()
        self.face.countdown(secs)
        deadline = time.time() + secs
        text = ""
        while not text and self.face.running and deadline - time.time() > 1.0:
            text = self.listen(start_timeout=deadline - time.time())
        self.face.countdown(0)
        if not text:
            self.mic.muted = True
            self.face.set(mood="sleepy")
            self.say("ठीक है, मैं सो रहा हूँ। जगाने के लिए हे सरस बोलो!" if hindi
                     else f"Okay, going to sleep. Say hey {config.ROBOT_NAME} to wake me up!")
            self.face.set(state="sleeping")
            time.sleep(2)
            self.face.set(state="idle", mood="happy")
            self.mic.muted = False
            self.after_speaking()
        return text

    def after_speaking(self):
        """Stop the mic from hearing SARAS's own voice still echoing."""
        time.sleep(0.25)
        self.mic.clear()

    # --------------------------------------------------------------- main loops
    def run(self):
        try:
            if self.text_mode:
                self.run_text()
                return
            while self.face.running:
                try:
                    self.run_voice()
                except (KeyboardInterrupt, EOFError):
                    raise
                except Exception:
                    # Anything unexpected: log it, wait, and start listening again
                    traceback.print_exc()
                    print("[saras] Recovering in 3 seconds...")
                    time.sleep(3)
                    self.mic.ensure_running()
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            self.face.running = False

    def run_text(self):
        """Type instead of talking (great for testing without a microphone)."""
        self.say(f"Hello! I am {config.ROBOT_NAME}. Type something to talk to me.")
        while self.face.running:
            self.announce_timers()
            text = input("\nYou: ").strip()
            if text.lower() in ("quit", "exit", "bye"):
                self.say("Bye bye!")
                break
            if text:
                self.face.set(state="thinking", subtitle=text)
                self.safe_respond(text)

    def run_voice(self):
        from .audio import beep
        if not getattr(self, "greeted", False):
            self.greeted = True
            self.mic.muted = True
            self.say(f"Hello! I am {config.ROBOT_NAME}. Say hey {config.ROBOT_NAME} to talk to me!")
            self.mic.muted = False
            self.after_speaking()

        while self.face.running:
            health.guard.cool_down()  # if the Pi is too hot, rest a bit first
            if not self.wait_for_wake_word():
                break
            self.music.duck()
            self.brain.camera_note = ""
            self.brain.person = ""  # new conversation: the camera will say who it is
            threading.Thread(target=self.look_around, daemon=True).start()
            self.mic.muted = True
            beep()
            self.mic.muted = False
            self.mic.clear()

            # Keep chatting until the user goes quiet for FOLLOW_UP_SECONDS
            timeout = config.FIRST_LISTEN_SECONDS
            prev_text = ""  # what they said before they paused and kept talking
            while self.face.running:
                deadline = time.time() + timeout
                text = self.listen(start_timeout=timeout)
                while not text and self.face.running and deadline - time.time() > 1.5:
                    text = self.listen(start_timeout=deadline - time.time())
                if prev_text and not (text and QUIET_RE.match(text.strip())):
                    # They kept talking after a pause: answer everything together
                    # (or, if it was only a noise, answer the first part again).
                    self.brain.forget_last_turn(prev_text)
                    text = f"{prev_text} {text}".strip()
                prev_text = ""
                if not text:
                    break
                print(f"You: {text}")
                self.face.set(subtitle=text)
                self.mic.muted = not config.BARGE_IN  # with barge-in the mic stays on
                asked_at = time.time()
                self.safe_respond(text)
                self.mic.muted = False
                if self.interrupted.is_set():
                    # The user is already talking: keep their words, listen right away
                    self.interrupted.clear()
                    prev_text = text  # they talked over the answer: add their new words and answer again
                    timeout = 4.0
                    continue
                self.after_speaking()
                timeout = config.FOLLOW_UP_SECONDS
            self.music.unduck()


def main():
    parser = argparse.ArgumentParser(description=f"Run {config.ROBOT_NAME} the robot")
    parser.add_argument("--text", action="store_true", help="type instead of using the microphone")
    parser.add_argument("--enter", action="store_true", help="press Enter instead of saying the wake word")
    parser.add_argument("--no-face", action="store_true", help="don't open the face window")
    args = parser.parse_args()

    saras = None

    def shutdown(*_):
        """Ctrl+C, systemd stop or closing the face: stop wheels and mic, exit quietly."""
        face.running = False
        from . import motors
        motors.cleanup()
        if saras is not None and saras.mic is not None:
            saras.mic.stop()
        print(f"\n{config.ROBOT_NAME} stopped. Bye!", flush=True)
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)  # systemd stops SARAS with SIGTERM

    face = FaceState()
    health.start()
    show_face = config.FACE_ENABLED and not args.no_face and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    try:
        saras = Saras(face, text_mode=args.text, wake_mode="enter" if args.enter else config.WAKE_MODE)
        if not show_face:
            saras.run()
            shutdown()
    except (KeyboardInterrupt, EOFError):
        shutdown()

    # The face window must run on the main thread; the robot runs beside it.
    worker = threading.Thread(target=saras.run, daemon=True)
    worker.start()
    try:
        from .face import run_face
        run_face(face)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"[face] Could not open face window: {e}")
        try:
            worker.join()
        except KeyboardInterrupt:
            pass
    shutdown()  # stop everything (wheels, mic, threads) when the face window closes


if __name__ == "__main__":
    sys.exit(main())
