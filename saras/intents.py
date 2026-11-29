"""
Quick local commands, handled right away without asking the AI.
This makes simple things (stop music, volume, time) feel instant, and keeps
SARAS useful when the internet is down.
"""
import datetime
import random
import re

# (pattern, music command). English + Hindi (Devanagari) + Hinglish.
MUSIC_COMMANDS = [
    (r"\b(stop|band karo|bandh karo)\b.*\b(music|song|gaana|gana)\b|\b(music|song|gaana|gana)\b.*\b(stop|band|bandh)\b|^stop( it)?$"
     r"|गाना बंद|म्यूजिक बंद|म्यूज़िक बंद|बंद करो", "stop"),
    (r"\bpause\b|रोको|रुको", "pause"),
    (r"\b(resume|continue)\b.*\b(music|song)?|फिर से चलाओ|वापस चलाओ", "resume"),
    (r"\b(next|skip)\b.*\b(song|track)?|अगला गाना|दूसरा गाना|गाना बदलो", "next"),
    (r"\b(volume up|louder|increase (the )?volume)\b|आवाज़ बढ़ाओ|आवाज बढ़ाओ|आवाज तेज", "volume_up"),
    (r"\b(volume down|quieter|softer|decrease (the )?volume)\b|आवाज़ कम|आवाज कम|धीरे", "volume_down"),
]

PLAY_RE = re.compile(r"^(?:hey\s+)?(?:saras[, ]+)?(?:please\s+)?play\s+(?:the\s+)?(?:song\s+)?(.+?)(?:\s+song)?(?:\s+on spotify)?[.!?]*$", re.I)

JOKES_EN = [
    "Why did the robot go on holiday? Because it needed to recharge its batteries!",
    "What do you call a pirate robot? Arrr two D two!",
    "Why was the computer cold? Because it left its Windows open!",
    "Why did the math book look sad? Because it had too many problems.",
]
JOKES_HI = [
    "टीचर ने पूछा, बताओ पानी का फॉर्मूला क्या है? बच्चा बोला, H I J K L M N O. टीचर: ये क्या है? बच्चा: आपने ही तो कहा था H to O!",
    "मैंने अपने फ़ोन से पूछा, तुम इतने गरम क्यों हो? फ़ोन बोला, क्योंकि मैं बहुत हॉट हूँ!",
]


def is_hindi(text):
    return bool(re.search(r"[ऀ-ॿ]", text))


def match_music_command(text):
    """Returns ('play', query) or (command, None) or None."""
    t = text.strip().lower()
    m = PLAY_RE.match(t)
    if m and m.group(1).strip() not in ("", "music", "song", "a song", "some music", "something"):
        return "play", m.group(1).strip()
    if len(t.split()) <= 6:  # only short sentences, so we don't misread questions
        for pattern, command in MUSIC_COMMANDS:
            if re.search(pattern, t):
                return command, None
    return None


def offline_answer(text):
    """Simple answers that work without internet. Returns None if unknown."""
    t = text.lower()
    hindi = is_hindi(text)
    now = datetime.datetime.now()
    if re.search(r"\btime\b|समय|टाइम|कितने बजे", t):
        return f"अभी {now.strftime('%I:%M')} बजे हैं।" if hindi else f"It's {now.strftime('%I:%M %p')}."
    if re.search(r"\b(date|day)\b|तारीख|दिन", t):
        return f"आज {now.strftime('%d %B %Y')} है।" if hindi else f"Today is {now.strftime('%A, %d %B %Y')}."
    if re.search(r"\bjoke\b|चुटकुला|जोक", t):
        return random.choice(JOKES_HI if hindi else JOKES_EN)
    if re.search(r"\b(hello|hi|hey)\b|नमस्ते|हेलो", t):
        return "नमस्ते! मैं सरस हूँ।" if hindi else "Hello! I am SARAS."
    if re.search(r"your name|who are you|तुम कौन|तुम्हारा नाम", t):
        return "मैं सरस हूँ, वेदांत का रोबोट।" if hindi else "I am SARAS, the robot Vedant built!"
    return None


def offline_sorry(text):
    if is_hindi(text):
        return "माफ़ करना, अभी इंटरनेट नहीं है, इसलिए मैं ठीक से सोच नहीं पा रहा।"
    return "Sorry, I can't reach the internet right now, so my big brain is offline. I can still tell the time, jokes, or play music!"


# ---------------------------------------------------------------- Phase 2
LOOK_RE = re.compile(
    r"what (do|can) you see|what('s| is) (this|that) |^what('s| is) (this|that)\b|what am i (holding|wearing|showing)"
    r"|look at (this|me|my)|can you see (me|this)|who is (this|in front)|describe (this|what you see)"
    r"|ये क्या है|यह क्या है|क्या दिख|क्या देख|मेरे हाथ में क्या|ये कौन है|यह कौन है", re.I)
TIMER_RE = re.compile(r"\b(timer|alarm|remind me)\b|टाइमर|अलार्म|याद दिला", re.I)
CANCEL_TIMER_RE = re.compile(r"(cancel|stop|delete).{0,15}(timer|alarm)|(टाइमर|अलार्म).{0,10}(बंद|हटा|कैंसिल)", re.I)
LOUDER_RE = re.compile(r"(speak|talk|say it|be) (a bit )?louder|louder please|can'?t hear you|तेज़ बोल|तेज बोल|ज़ोर से बोल|जोर से बोल|सुनाई नहीं", re.I)
SOFTER_RE = re.compile(r"(speak|talk|be) (more )?(softer|quieter|slowly|quietly)|too loud|धीरे बोल|आवाज़ धीरे|बहुत तेज़ बोल", re.I)


def match_skill(text):
    """Instant local commands for SARAS."""
    from .skills import parse_duration

    t = text.strip()
    motor_text = t.lower().strip(" .!?")

    # Remove SARAS wake word before checking the command
    if motor_text.startswith("hey saras"):
        motor_text = motor_text[len("hey saras"):].lstrip(" ,.:!?-")
    elif motor_text.startswith("saras"):
        motor_text = motor_text[len("saras"):].lstrip(" ,.:!?-")

    motor_text = motor_text.strip(" .!?")

    # MOTOR COMMANDS - duplicate transcript support
    command_text = motor_text.lower()

    if "stop moving" in command_text or "stop the motor" in command_text:
        return "motor", "stop"

    if "move backward" in command_text or "go backward" in command_text:
        return "motor", "backward"

    if "move forward" in command_text or "go forward" in command_text:
        return "motor", "forward"

    # MOTOR COMMANDS - handle duplicated speech recognition
    import re

    if re.search(r"\\b(?:stop moving|stop the motor|halt)\\b", motor_text):
        return "motor", "stop"

    if re.search(r"\\b(?:move|go)\\s+backward\\b|\\breverse\\b", motor_text):
        return "motor", "backward"

    if re.search(r"\\b(?:move|go)\\s+forward\\b|\\bgo ahead\\b", motor_text):
        return "motor", "forward"


    if motor_text in (
        "go forward", "move forward", "forward",
        "go ahead", "move ahead",
        "saras forward", "saras go forward"
    ):
        return "motor", "forward"

    if motor_text in (
        "go backward", "move backward", "backward",
        "reverse", "saras go backward"
    ):
        return "motor", "backward"

    if motor_text in (
        "stop moving", "stop the motor", "halt",
        "saras stop"
    ):
        return "motor", "stop"

    # TIMER
    if CANCEL_TIMER_RE.search(t):
        return "cancel_timer", None

    if TIMER_RE.search(t):
        seconds = parse_duration(t)
        if seconds:
            label = ""
            m = re.search(
                r"\bfor (?:the |my )?([a-z ]+?)$",
                t.lower().rstrip(".!?")
            )
            if m and not re.search(
                r"\d|minute|second|hour", m.group(1)
            ):
                label = m.group(1)
            return "timer", (seconds, label)

    # SPEAKER VOLUME
    if LOUDER_RE.search(t):
        return "voice_volume", +15

    if SOFTER_RE.search(t):
        return "voice_volume", -15

    # CAMERA
    if LOOK_RE.search(t):
        return "look", t

    return None

