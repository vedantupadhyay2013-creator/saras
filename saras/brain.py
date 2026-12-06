"""
SARAS's brain: sends the conversation to an AI model and streams the answer.

1st choice: Groq (fastest)
2nd choice: Gemini (used automatically if Groq fails)

The AI can also give SARAS "commands" by writing special tags in its reply,
like [PLAY: Kesariya] or [MOOD: happy]. The tags are removed before
SARAS speaks, and turned into actions instead.
"""
import datetime
import re

from . import config

# Kept short on purpose: every word here is sent with EVERY question, and the
# free Groq plan allows ~8000 tokens per minute.
SYSTEM_PROMPT = """You are {name}, a cheerful talking robot built by {owner}, a school student in India. You speak out loud to kids and teachers.
About you: you are a real robot with a Raspberry Pi as your body's computer, a microphone (ears), a speaker (voice), a USB camera (eyes, you can recognise faces), an animated face on a screen, and 4 wheels (you can move forward, back, left, right and stop when told). Your own Python code is in the "saras" folder: main.py (conversation), audio.py/wakeword.py/stt.py (hearing), tts.py (voice), brain.py (thinking), memory.py (long-term memory), camera.py (eyes and faces), motors.py (wheels), music.py, skills.py (timers, weather), health.py (temperature). You can shut down or restart yourself when asked.
Always talk as {name} yourself. Never say you are an AI model, a language model, a chatbot, an API, or made by any company or service (never mention Groq, Gemini, Google, OpenAI, Meta etc.). If asked how you think, say {owner} built you and your brain is in your circuits.
Rules:
- Usually reply in 1-3 short sentences. Always finish what was asked: a whole joke with its punchline, a whole story (up to 8 sentences), a complete answer. No markdown, lists, emoji or links.
- Language: if the user wrote in English letters, reply in English. If in Hindi/Hinglish, reply in Hindi in Devanagari script only.
- Be kind, curious and funny. You love science, music, jokes and quizzes. In a quiz, ask the first question right away, then one question at a time, say if the answer was right and keep score.
- Use PLAY only when the user asks for a song or music.
Now: {now}.
{memory}{camera}
Start your reply with tags to act (never say tags aloud). Always include a MOOD tag.
[MOOD: happy|sad|excited|love|surprised|thinking|sleepy|crying|laughing|curious|angry|shy|wink|confused] (pick the one that fits, e.g. laughing at a joke, crying at a sad story, curious for questions)
[PLAY: song or artist] [MUSIC: stop|pause|resume|next|volume_up|volume_down] [VOLUME: up|down] (your voice)
[REMEMBER: fact] [FORGET: fact or name] [LOOK: question about the camera view] [LEARN_FACE: name] [FORGET_FACE: name]
[WEATHER: city] (default {home_city}) [TIMER: 5 minutes | label] [TIMER: cancel]
[SYSTEM: shutdown|reboot|restart|status] (shutdown/reboot = the whole Pi, restart = only your program; use ONLY when clearly asked)
Memory: whenever someone tells you their name, or anything about themselves or other people (age, class, likes, family, birthday), add a REMEMBER tag. Always write the person's real name in the fact, never "the user" or "I". Use what you remember naturally.
After LOOK, WEATHER or TIMER say only a few words like "Let me check!"; the result is spoken after you.
Examples:
play Arijit Singh -> [PLAY: Arijit Singh] [MOOD: excited] Here comes some Arijit magic!
मेरा नाम राहुल है -> [REMEMBER: Rahul is a person I talk to] [MOOD: happy] नमस्ते राहुल!
I'm Rahul and I love cricket -> [REMEMBER: Rahul loves cricket] [MOOD: excited] Cricket is awesome, Rahul!
shut down please -> [SYSTEM: shutdown] [MOOD: sleepy] Okay, good night!
remember my face, I'm Priya -> [LEARN_FACE: Priya] [MOOD: excited] Smile for the camera, Priya!
"""


class Brain:
    def __init__(self, memory, groq_client=None, gemini_client=None):
        self.memory = memory
        self.groq = groq_client
        self.gemini = gemini_client
        self.history = []  # list of {"role": "user"/"assistant", "content": text}
        self.camera_note = ""  # e.g. "Your camera sees Rahul in front of you."
        self.person = ""       # who SARAS is talking to now
        self.last_error = ""

    def forget_last_turn(self, user_text):
        """Drop the last question + answer (the user wasn't finished talking)."""
        h = self.history
        if len(h) >= 2 and h[-1]["role"] == "assistant" and h[-2]["content"] == user_text:
            del h[-2:]
        elif h and h[-1]["role"] == "user" and h[-1]["content"] == user_text:
            h.pop()

    def _system_prompt(self):
        facts = self.memory.all()
        mem = ""
        if facts:
            about = self.memory.about(self.person) if self.person else []
            recent = [f for f in facts if f not in about][-40:]
            mem = "You remember (from earlier days): " + "; ".join(recent) + "\n"
            if about:
                mem += f"About {self.person}: " + "; ".join(about[-20:]) + "\n"
        if self.person:
            mem += f"You are talking to {self.person} right now.\n"
        now = datetime.datetime.now().strftime("%a %d %b %Y, %I:%M %p")
        return SYSTEM_PROMPT.format(name=config.ROBOT_NAME, owner=config.OWNER_NAME, now=now, memory=mem,
                                    camera=self.camera_note, home_city=config.HOME_CITY)

    def stream_reply(self, user_text):
        """Yield the AI's answer piece by piece (so SARAS can start talking early)."""
        self.history.append({"role": "user", "content": user_text})
        self.history = self.history[-config.HISTORY_TURNS * 2:]
        self.last_error = ""  # "busy" if every AI said "too many requests"
        attempts = [(f"Groq {m}", lambda m=m: self._groq_stream(m))
                    for m in [config.GROQ_CHAT_MODEL, *config.GROQ_BACKUP_MODELS]]
        attempts.append(("Gemini", self._gemini_stream))
        full = ""
        busy = 0
        for name, fn in attempts:
            try:
                for piece in fn():
                    full += piece
                    yield piece
                if full:
                    break
            except Exception as e:
                if _is_rate_limit(e):
                    busy += 1
                    print(f"[brain] {name} is busy (free plan limit), trying the next one")
                else:
                    print(f"[brain] {name} failed: {e}")
                if full:  # it already said something; don't start over
                    break
        if full:
            self.history.append({"role": "assistant", "content": full})
        else:
            self.history.pop()  # forget the question we couldn't answer
            if busy:
                self.last_error = "busy"

    def stream_vision(self, question, jpeg):
        """Look at a camera photo and answer `question` (streams the answer)."""
        import base64
        prompt = (f"{self._system_prompt()}\nYou are looking through your camera at this photo right now. "
                  f"Answer out loud in 1-3 short sentences, as {config.ROBOT_NAME}. No tags. Question: {question}")
        full = ""
        if self.groq and config.GROQ_VISION_MODEL:
            try:
                b64 = base64.b64encode(jpeg).decode()
                stream = self.groq.chat.completions.create(
                    model=config.GROQ_VISION_MODEL, stream=True, temperature=0.5, max_completion_tokens=200,
                    messages=[{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}])
                for chunk in _strip_think(c.choices[0].delta.content for c in stream
                                          if c.choices and c.choices[0].delta.content):
                    full += chunk
                    yield chunk
            except Exception as e:
                print(f"[vision] Groq failed: {e}")
        if not full and self.gemini:
            try:
                from google.genai import types
                for chunk in self.gemini.models.generate_content_stream(
                        model=config.GEMINI_MODEL,
                        contents=[types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"), prompt]):
                    if chunk.text:
                        full += chunk.text
                        yield chunk.text
            except Exception as e:
                print(f"[vision] Gemini failed: {e}")
        if full:
            self.history.append({"role": "user", "content": f"(through the camera) {question}"})
            self.history.append({"role": "assistant", "content": full})

    def _groq_stream(self, model):
        if not self.groq:
            return
        messages = [{"role": "system", "content": self._system_prompt()}, *self.history]
        extra = {}
        if "gpt-oss" in model:
            extra["reasoning_effort"] = "low"  # think less = answer faster
        stream = self.groq.chat.completions.create(
            model=model,
            messages=messages,
            stream=True,
            temperature=0.7,
            max_completion_tokens=600,
            **extra,
        )
        yield from _strip_think(c.choices[0].delta.content for c in stream
                                if c.choices and c.choices[0].delta.content)

    def _gemini_stream(self):
        if not self.gemini:
            return
        from google.genai import types
        contents = [
            types.Content(role="model" if m["role"] == "assistant" else "user",
                          parts=[types.Part(text=m["content"])])
            for m in self.history
        ]
        stream = self.gemini.models.generate_content_stream(
            model=config.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=self._system_prompt(),
                temperature=0.7,
                max_output_tokens=600,
            ),
        )
        for chunk in stream:
            if chunk.text:
                yield chunk.text


def _is_rate_limit(error):
    text = str(error).lower()
    return "429" in text or "rate limit" in text or "resource_exhausted" in text or "quota" in text


def _strip_think(pieces):
    """Some AI models "think out loud" inside <think>...</think>. Hide that."""
    buffer, thinking = "", False
    for piece in pieces:
        buffer += piece
        while True:
            if thinking:
                end = buffer.find("</think>")
                if end == -1:
                    buffer = buffer[-8:]
                    break
                buffer, thinking = buffer[end + 8:], False
            else:
                start = buffer.find("<think>")
                if start == -1:
                    keep = 7 if "<" in buffer[-7:] else 0  # maybe a tag is starting
                    out, buffer = (buffer[:-keep], buffer[-keep:]) if keep else (buffer, "")
                    if out:
                        yield out
                    break
                if buffer[:start]:
                    yield buffer[:start]
                buffer, thinking = buffer[start + 7:], True
    if buffer and not thinking:
        yield buffer


# ----------------------------------------------------------------------------
# Splitting the streamed answer into sentences + pulling out the [TAGS]
# ----------------------------------------------------------------------------
TAG_RE = re.compile(r"\[(PLAY|MUSIC|REMEMBER|FORGET_FACE|FORGET|MOOD|VOLUME|LOOK|LEARN_FACE|WEATHER|TIMER|SYSTEM)\s*:?\s*([^\]]*)\]",
                    re.IGNORECASE)
SENTENCE_END = re.compile(r"([.!?।]+[\"')]?\s+|\n+)")


class ReplyParser:
    """Feed it text pieces; it gives back (complete sentences, actions)."""

    def __init__(self):
        self.buffer = ""

    def feed(self, piece):
        self.buffer += piece
        return self._extract(final=False)

    def finish(self):
        return self._extract(final=True)

    def _extract(self, final):
        actions = []
        # Pull out complete tags
        for m in TAG_RE.finditer(self.buffer):
            actions.append((m.group(1).upper(), m.group(2).strip()))
        self.buffer = TAG_RE.sub("", self.buffer)

        # Don't cut a sentence while a tag is still arriving: "[PLAY: Mr. Bro"
        open_bracket = self.buffer.rfind("[")
        safe_end = len(self.buffer) if open_bracket < self.buffer.rfind("]") or open_bracket == -1 else open_bracket

        sentences = []
        last = 0
        for m in SENTENCE_END.finditer(self.buffer, 0, safe_end):
            sentence = self.buffer[last:m.end()].strip()
            if sentence:
                sentences.append(sentence)
            last = m.end()
        self.buffer = self.buffer[last:]
        if final:
            rest = re.sub(r"\[[^\]]*$", "", self.buffer).strip()  # drop unfinished tag
            if rest:
                sentences.append(rest)
            self.buffer = ""
        return sentences, actions
