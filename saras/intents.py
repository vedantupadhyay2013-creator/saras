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

    # MOTORS (wheels) - short direct commands only
    from .motors import is_moving
    motor = match_motor(t, moving=is_moving())
    if motor:
        return "motor", motor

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

# ---------------------------------------------------------------- motors
# Voice commands for the wheels. English, Hindi (Devanagari) and Hinglish,
# as the speech-to-text may write any of them. Only SHORT direct commands
# count, so a question like "how do I go forward in life?" never moves SARAS.
# Matching is done on whole words (Hindi vowel signs break regex \b).
_MOTOR_FILLER = set("""
hey hi hello ok okay please plz saras sarus cyrus robot now quickly little bit a the and then can you could would will just
thoda thodi zara jaldi abhi na ji bhai
सरस रोबोट थोड़ा थोडा थोड़ी ज़रा जरा जल्दी अभी प्लीज़ प्लीज कृपया ना जी हे हेलो आप तुम भाई
""".split())
_MOTOR_QUESTION = set("""
how what why when where who which should does did is are am will
क्या कैसे क्यों कब कहाँ कहां कौन किधर
""".split())
_MOTOR_VERBS = set("""
move go drive run come turn spin rotate walk roll
chalo chal chalna chaliye jao ja jaiye aao mudo mud muddo ghumo ghoomo badho hato
चलो चल चलना चलिए जाओ जा जाइए आओ मुड़ो मुड़ मुडो घूमो घुमो बढ़ो बढ़ हटो
""".split())
_MOTOR_DIRECTIONS = {
    "forward": set("forward forwards ahead straight aage age seedha sidha आगे सीधा सीधे".split()),
    "backward": set("backward backwards back reverse peeche piche peechhe पीछे".split()),
    "left": set("left baaye baye bayen बाएँ बाएं बायें बाँए बाये लेफ्ट".split()),
    "right": set("right daaye daye dayen दाएँ दाएं दायें दाँए दाये राइट".split()),
}
# A bare direction is enough for these; "left"/"right"/"back" need a verb,
# so "you're right" or "I left it" never move SARAS.
_MOTOR_BARE_OK = {"forward", "forwards", "aage", "आगे", "backward", "backwards", "reverse", "peeche", "पीछे"}
# Always "stop the wheels"
_MOTOR_STOP = {
    "stop moving", "stop motor", "stop motors", "stop wheels", "stop driving", "stop car", "stop there",
    "halt", "freeze", "brake", "ruk jao", "rukh jao", "ruk ja", "tham jao", "thamo",
    "रुक जाओ", "रुक जा", "थम जाओ", "थमो", "मोटर रोको", "मोटर बंद करो", "गाड़ी रोको",
}
# "stop" / "रुको" also stop the wheels, but ONLY while they are moving
# (otherwise those words are for the music player).
_MOTOR_STOP_IF_MOVING = {"stop", "stop it", "stop stop", "ruko", "ruk", "रुको", "रुक", "बस"}


def match_motor(text, moving=False):
    """Returns 'forward' / 'backward' / 'left' / 'right' / 'stop', or None."""
    t = re.sub(r"[.,!?।:;\"'()\-]+", " ", text.lower())
    words = [w for w in t.split() if w not in _MOTOR_FILLER]
    if not words or "?" in text or any(w in _MOTOR_QUESTION for w in words):
        return None
    phrase = " ".join(words)
    if phrase in _MOTOR_STOP or (moving and phrase in _MOTOR_STOP_IF_MOVING):
        return "stop"
    if len(words) > 4:
        return None
    found = {cmd for cmd, names in _MOTOR_DIRECTIONS.items() if any(w in names for w in words)}
    if len(found) != 1:
        return None  # no direction, or confusing like "left right"
    command = found.pop()
    if any(w in _MOTOR_VERBS for w in words):
        return command
    if len(words) == 1 and words[0] in _MOTOR_BARE_OK:
        return command
    return None
