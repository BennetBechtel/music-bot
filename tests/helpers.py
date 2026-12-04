from musicbot.audio.track import Track


def make_track(name: str, duration: int | None = 100, *, is_live: bool = False) -> Track:
    url = f"https://www.youtube.com/watch?v={name}"
    return Track(title=name, requester_id=1, link=url, duration=duration, url=url, is_live=is_live)
