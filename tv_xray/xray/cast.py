"""The published cast of a show (TVmaze, no key) or a film (TMDB, free key)."""
import asyncio, logging
from . import youtube
from .photos import TMDB_IMAGES
from .titles import alike, pick_episode, plain

log = logging.getLogger('xray.cast')
TVMAZE, TMDB = 'https://api.tvmaze.com', 'https://api.themoviedb.org/3'
MOST = 80


class Cast:
    def __init__(self, http, tmdb_token=''):
        self.http, self.tmdb_token, self.kept = http, tmdb_token, {}

    async def get(self, url, **params):
        headers = {}
        if url.startswith(TMDB):
            if self.tmdb_token.count('.') == 2: headers['Authorization'] = 'Bearer ' + self.tmdb_token
            else: params['api_key'] = self.tmdb_token        # the short key, rather than the read access token
        async with self.http.get(url, params=params, headers=headers) as r:
            if r.status == 404: return None
            r.raise_for_status()
            return await r.json()

    async def find(self, what):
        """-> {'name', 'people': [{'actor', 'character', 'voice', 'id', 'from', 'photo'}]}, or None."""
        key = (what['kind'], what['title'], what['season'], what['episode'], what['episode_name'])
        if key not in self.kept:
            found = None
            try:
                if what['kind'] == 'show': found = await self.show(what)
                elif what['kind'] == 'film': found = await self.film(what)
                elif what['app'].lower() == 'youtube':
                    text = await youtube.description(self.http, what)
                    if not text: return None                  # try again next time
                    found = {'name': what['channel'], 'people': [], 'description': text}
            except Exception as e:                            # still worth asking without a cast; try the lookup again next time
                log.warning('no cast for %s: %s', what['title'], type(e).__name__)
                return None
            self.kept[key] = found
        return self.kept[key]

    async def show(self, what):
        s = await self.get(f'{TVMAZE}/singlesearch/shows', q=what['title'])
        if not s or alike(s['name'], what['title']) < .6: return None
        main, episodes = await asyncio.gather(self.get(f"{TVMAZE}/shows/{s['id']}/cast"), self.get(f"{TVMAZE}/shows/{s['id']}/episodes"))
        e = pick_episode(episodes or [], what['season'], what['episode'], what['episode_name'])
        guests = await self.get(f"{TVMAZE}/episodes/{e['id']}/guestcast") if e else []
        people, seen = [], set()
        for c in (guests or []) + (main or []):
            k = (c['person']['id'], c['character']['name'])
            if k in seen: continue
            seen.add(k)
            people.append({'actor': c['person']['name'], 'character': c['character']['name'], 'voice': bool(c.get('voice')) or s.get('type') == 'Animation',
                           'id': c['person']['id'], 'from': 'tvmaze', 'photo': (c['person'].get('image') or {}).get('medium') or ''})
        return {'name': s['name'], 'summary': (e or {}).get('summary') or '', 'people': people[:MOST]}

    async def film(self, what):
        if not self.tmdb_token: return None
        found = (await self.get(f'{TMDB}/search/movie', query=what['title']) or {}).get('results', [])
        found = [f for f in found if alike(f['title'], what['title']) > .6 or alike(f.get('original_title'), what['title']) > .6][:5]
        if not found: return None
        full = await asyncio.gather(*(self.get(f"{TMDB}/movie/{f['id']}", append_to_response='credits') for f in found))
        full = [f for f in full if f]
        # Remakes share a title but seldom a length.
        minutes = (what['duration'] or 0) / 60
        f = next((f for f in full if minutes and f.get('runtime') and abs(f['runtime'] - minutes) < 4), full[0])
        cartoon = any(g['name'] == 'Animation' for g in f.get('genres', []))
        return {'name': f['title'], 'summary': f.get('overview') or '', 'people': [
            {'actor': c['name'], 'character': (c.get('character') or '').replace(' (voice)', ''), 'voice': cartoon or '(voice)' in (c.get('character') or ''),
             'id': c['id'], 'from': 'tmdb', 'photo': TMDB_IMAGES + c['profile_path'] if c.get('profile_path') else ''} for c in f['credits']['cast'][:MOST]]}

    async def known_for(self, person, besides):
        """Up to two other titles. Never worth failing over."""
        try:
            if person['from'] == 'tvmaze':
                rows = await self.get(f"{TVMAZE}/people/{person['id']}/castcredits", embed='show') or []
                rows = sorted((r['_embedded']['show'] for r in rows if not r.get('self')), key=lambda s: -(s.get('weight') or 0))
                names = [r['name'] for r in rows]
            else:
                rows = (await self.get(f"{TMDB}/person/{person['id']}/combined_credits") or {}).get('cast', [])
                rows = [r for r in rows if not (r.get('character') or '').lower().startswith(('self', 'himself', 'herself'))]
                names = [r.get('title') or r.get('name') for r in sorted(rows, key=lambda r: -(r.get('vote_count') or 0))]
            out = []
            for n in names:
                if n and plain(n) != plain(besides) and n not in out: out.append(n)
            return out[:2]
        except Exception as e:
            log.warning('nothing else for %s: %s', person['actor'], type(e).__name__)
            return []
