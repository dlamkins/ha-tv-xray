"""What the Apple TV says is playing -> what kind of thing it is. No network here."""
import difflib, re

# Apps where the "artist" is a channel or a streamer. There is no published cast.
CHANNEL_APPS = {'youtube', 'twitch', 'tiktok', 'vimeo', 'podcasts'}
# Matches, news and other live television.
LIVE_APPS = {'espn', 'fubo', 'sling'}
EPISODE = re.compile(r'\bS(?:eason)?\s*(\d+)\s*[:,·\-]?\s*E(?:p(?:isode)?)?\.?\s*(\d+)\b\s*[:\-–·]?\s*(.*)', re.I)


def plain(s):
    return ' '.join(re.findall(r"[^\W_]+", (s or '').lower().replace("'", '').replace('’', '')))


def alike(a, b):
    return difflib.SequenceMatcher(None, plain(a), plain(b)).ratio()


def number(v):
    try: return int(v)
    except (TypeError, ValueError): return None


def understand(now):
    """now: app, title, artist, series, season, episode, duration (what Home Assistant has; any may be missing)."""
    app, title, artist, series = (str(now.get(k) or '').replace('\xa0', ' ').strip() for k in ('app', 'title', 'artist', 'series'))
    out = {'app': app, 'title': title, 'channel': '', 'season': number(now.get('season')), 'episode': number(now.get('episode')),
           'episode_name': '', 'description': '', 'regulars': [], 'duration': number(now.get('duration'))}
    if plain(app) in CHANNEL_APPS: return {**out, 'kind': 'channel', 'channel': artist}
    if plain(app) in LIVE_APPS: return {**out, 'kind': 'live', 'channel': artist}
    # Disney+: title "Star Wars Rebels", artist "S2:E14 Legends of the Lasat". Others put it in the title.
    for text, other in ((artist, title), (title, series or artist)):
        m = EPISODE.search(text)
        if m:
            name = series or other or text[:m.start()].strip(' -–:·')
            return {**out, 'kind': 'show', 'title': name, 'season': int(m[1]), 'episode': int(m[2]), 'episode_name': m[3].strip()}
    if series: return {**out, 'kind': 'show', 'title': series, 'episode_name': title}
    return {**out, 'kind': 'film' if title else 'unknown'}


def pick_episode(episodes, season, number, name):
    """Services number episodes differently (Disney+'s S2:E14 of Rebels is TVmaze's S2E13), so the name goes first."""
    if name:
        best = max(episodes, key=lambda e: alike(e.get('name'), name), default=None)
        if best and alike(best.get('name'), name) > .85: return best
    return next((e for e in episodes if (e.get('season'), e.get('number')) == (season, number)), None)
