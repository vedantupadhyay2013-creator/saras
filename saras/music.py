"""
Music player.

Spotify (needs Spotify Premium): SARAS searches the song and tells a
Spotify Connect device to play it. On the Raspberry Pi, the "raspotify"
program turns the Pi itself into a Spotify speaker called "SARAS".

Fallback: if Spotify isn't set up or fails, SARAS plays MP3 files from the
`music/` folder.
"""
import random
import shutil
import signal
import subprocess
import threading

from . import config

SPOTIFY_SCOPE = "user-read-playback-state user-modify-playback-state"


def make_spotify_auth(open_browser=True):
    from spotipy.oauth2 import SpotifyOAuth
    return SpotifyOAuth(
        client_id=config.SPOTIFY_CLIENT_ID,
        client_secret=config.SPOTIFY_CLIENT_SECRET,
        redirect_uri=config.SPOTIFY_REDIRECT_URI,
        scope=SPOTIFY_SCOPE,
        cache_path=str(config.SPOTIFY_CACHE),
        open_browser=open_browser,
    )


class MusicPlayer:
    def __init__(self):
        self.sp = None
        self.volume = 70
        self.volume_allowed = True  # False if the Spotify device refuses volume changes
        self._ducked = False
        if config.SPOTIFY_CLIENT_ID and config.SPOTIFY_CACHE.exists():
            try:
                import spotipy
                self.sp = spotipy.Spotify(auth_manager=make_spotify_auth(open_browser=False),
                                          requests_timeout=5)
                print("[music] Spotify ready")
            except Exception as e:
                print(f"[music] Spotify not available: {e}")
        elif config.SPOTIFY_CLIENT_ID:
            print("[music] Spotify not logged in yet. Run: python -m saras.spotify_login")
        self.local = LocalPlayer()

    # ---------- Spotify helpers ----------
    def _device(self):
        """Pick the Spotify device to play on. Returns (id, name) or (None, None)."""
        devices = self.sp.devices().get("devices", [])
        if not devices:
            return None, None
        wanted = config.SPOTIFY_DEVICE_NAME.lower()
        chosen = None
        for d in devices:
            if wanted and d["name"].lower() == wanted:
                chosen = d
        if chosen is None:
            chosen = next((d for d in devices if d["is_active"]), devices[0])
            if wanted:
                names = ", ".join(d["name"] for d in devices)
                print(f"[music] Device '{config.SPOTIFY_DEVICE_NAME}' not found (I can see: {names}). "
                      f"Using '{chosen['name']}' instead.")
        if chosen.get("supports_volume") is False:
            self.volume_allowed = False
        return chosen["id"], chosen["name"]

    def _set_volume(self, percent, device=None):
        """Change Spotify's volume. Some devices (often phones) don't allow it.
        Returns True if it worked."""
        if not self.sp or not self.volume_allowed:
            return False
        try:
            self.sp.volume(percent, device_id=device)
            return True
        except Exception as e:
            if "VOLUME_CONTROL_DISALLOW" in str(e) or "403" in str(e):
                print("[music] This Spotify device doesn't allow volume control - using pause/speaker volume instead")
                self.volume_allowed = False
            else:
                print(f"[music] Spotify volume error: {e}")
            return False

    def _spotify(self, action):
        """Run a Spotify action; returns True if it worked."""
        if not self.sp:
            return False
        try:
            action()
            return True
        except Exception as e:
            print(f"[music] Spotify error: {e}")
            return False

    # ---------- Commands ----------
    def play(self, query):
        """Returns a short message about what happened (for logs)."""
        def spotify_play():
            results = self.sp.search(q=query, type="track", limit=10)
            tracks = results["tracks"]["items"]
            if not tracks:
                raise RuntimeError(f"No song found for '{query}'")
            device, device_name = self._device()
            if not device:
                raise RuntimeError(
                    "No Spotify device found. On your phone's Spotify app (same Wi-Fi), tap the "
                    "devices icon and pick 'SARAS' once. Also check: systemctl status raspotify")
            self.local.stop()
            self.sp.start_playback(device_id=device, uris=[t["uri"] for t in tracks])
            print(f"[music] Spotify playing on '{device_name}': {tracks[0]['name']} - {tracks[0]['artists'][0]['name']}")
            self._set_volume(self.volume, device)  # nice to have; music keeps playing if refused

        if self._spotify(spotify_play):
            return True
        return self.local.play(query)

    def stop(self):
        self.local.stop()
        self._spotify(lambda: self.sp.pause_playback())

    def pause(self):
        self.local.pause()
        self._spotify(lambda: self.sp.pause_playback())

    def resume(self):
        if self.local.is_playing():
            self.local.resume()
        else:
            self._spotify(lambda: self.sp.start_playback())

    def next(self):
        if self.local.is_playing():
            self.local.next()
        else:
            self._spotify(lambda: self.sp.next_track())

    def change_volume(self, step):
        self.volume = max(10, min(100, self.volume + step))
        if not self._set_volume(self.volume):
            # Device won't let us change Spotify's volume: change the Pi's speaker instead
            from .skills import change_speaker_volume
            change_speaker_volume(15 if step > 0 else -15)

    def do(self, command):
        command = command.lower().strip()
        actions = {
            "stop": self.stop, "pause": self.pause, "resume": self.resume,
            "play": self.resume, "next": self.next,
            "volume_up": lambda: self.change_volume(20),
            "volume_down": lambda: self.change_volume(-20),
        }
        if command in actions:
            threading.Thread(target=actions[command], daemon=True).start()

    # Turn music down while SARAS listens/talks, then back up.
    def duck(self):
        if self.local.is_playing():
            self.local.pause()
            self._ducked = "local"
        elif self.sp:
            def lower():
                pb = self.sp.current_playback()
                if pb and pb.get("is_playing"):
                    if self._set_volume(15):
                        self._ducked = "spotify"
                    else:  # can't turn it down -> pause while SARAS listens
                        self.sp.pause_playback()
                        self._ducked = "spotify_paused"
            threading.Thread(target=lambda: self._spotify(lower), daemon=True).start()

    def unduck(self):
        ducked, self._ducked = self._ducked, False
        if ducked == "local":
            self.local.resume()
        elif ducked == "spotify_paused":
            threading.Thread(target=lambda: self._spotify(lambda: self.sp.start_playback()), daemon=True).start()
        elif ducked == "spotify":
            threading.Thread(target=lambda: self._set_volume(self.volume), daemon=True).start()


class LocalPlayer:
    """Plays MP3/WAV files from the music/ folder using mpv or ffplay."""

    def __init__(self):
        self.process = None
        self.paused = False
        if shutil.which("mpv"):
            self.cmd = ["mpv", "--no-video", "--really-quiet"]
        elif shutil.which("ffplay"):
            self.cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]
        else:
            self.cmd = None

    def _songs(self):
        folder = config.LOCAL_MUSIC_DIR
        return sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".mp3", ".wav", ".ogg", ".m4a", ".flac"))

    def play(self, query=""):
        songs = self._songs()
        if not songs or not self.cmd:
            print("[music] No local songs found (put MP3 files in the music/ folder)")
            return False
        words = [w for w in query.lower().split() if len(w) > 2]
        matches = [s for s in songs if any(w in s.stem.lower() for w in words)]
        song = random.choice(matches or songs)
        self.stop()
        self.process = subprocess.Popen([*self.cmd, str(song)],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"[music] Playing local file: {song.name}")
        return True

    def is_playing(self):
        return self.process is not None and self.process.poll() is None

    def pause(self):
        if self.is_playing() and not self.paused:
            self.process.send_signal(signal.SIGSTOP)
            self.paused = True

    def resume(self):
        if self.is_playing() and self.paused:
            self.process.send_signal(signal.SIGCONT)
            self.paused = False

    def next(self):
        self.play()

    def stop(self):
        if self.is_playing():
            self.resume()
            self.process.terminate()
        self.process = None
        self.paused = False
