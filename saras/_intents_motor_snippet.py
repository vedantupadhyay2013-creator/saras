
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
