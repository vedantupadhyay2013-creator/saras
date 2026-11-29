"""
One-time Spotify login.

Run on a computer with a web browser:
    python -m saras.spotify_login

It saves a login token in data/.spotify_cache. Copy that file to the
Raspberry Pi (same folder) and SARAS can control Spotify from then on.
"""
import spotipy

from . import config
from .music import make_spotify_auth


def main():
    if not config.SPOTIFY_CLIENT_ID or not config.SPOTIFY_CLIENT_SECRET:
        print("Put SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET in your .env file first.")
        return
    config.SPOTIFY_CACHE.parent.mkdir(parents=True, exist_ok=True)
    sp = spotipy.Spotify(auth_manager=make_spotify_auth(open_browser=True))
    me = sp.current_user()
    print(f"\nLogged in as: {me.get('display_name')} ({me.get('product')} account)")
    if me.get("product") != "premium":
        print("WARNING: Spotify only lets apps control playback on Premium accounts.")
    devices = sp.devices().get("devices", [])
    print("Spotify devices visible right now:")
    for d in devices:
        print(f"  - {d['name']} ({d['type']})")
    if not devices:
        print("  (none)")
        print("  -> On your phone's Spotify app (same Wi-Fi as the Pi), tap the devices icon")
        print("     and pick 'SARAS' once, play any song, then run this again.")
        print("  -> Still nothing? On the Pi run: systemctl status raspotify")
    print(f"\nToken saved to {config.SPOTIFY_CACHE}")


if __name__ == "__main__":
    main()
