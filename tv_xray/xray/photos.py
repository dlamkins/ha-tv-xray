"""A photo for a card. Actors: the one that belongs to them in the cast list. Others are looked up by name, and get none unless the person found fits."""
import asyncio, base64, io, logging, re
from urllib.parse import quote
from PIL import Image
from yarl import URL
from .titles import plain

log = logging.getLogger('xray.photos')
WIKIPEDIA, TMDB, TMDB_IMAGES = 'https://en.wikipedia.org/api/rest_v1/page/summary/', 'https://api.themoviedb.org/3', 'https://image.tmdb.org/t/p/w185'
SIZE = 240, 360                                               # the card shows it 104 wide, on a screen with two real pixels to each
ONLINE = r'youtuber|vlogger|streamer|podcaster|influencer|internet (?:personality|celebrity)|content creator|youtube|twitch'
KNOWN = ONLINE + (r'|act(?:or|ress)|comedian|presenter|host|broadcaster|journalist|musician|singer|rapper|songwriter|player|footballer|driver|boxer|wrestler|athlete|coach'
                  r'|politician|president|filmmaker|director|producer|writer|author|chef|model|dancer|magician|engineer|scientist|communicator|critic|commentator|personality')
COMMON = {'the', 'and', 'channel', 'show', 'guest', 'main', 'video', 'videos'}


def fits(person, about):
    """Is `about` (a short description of whoever was found by that name) likely to be this person? Names are shared, and "Ninja" is also a Japanese spy."""
    about = about.lower()
    if not person.get('regular'): return bool(re.search(rf'\b(?:{KNOWN})s?\b', about))
    # Someone who runs or often appears on a channel: known for that, or for the same thing as Gemini says.
    role = {w for w in plain(person.get('role')).split() if len(w) > 3 and w not in COMMON}
    return bool(re.search(rf'\b(?:{ONLINE})s?\b', about) or role & set(plain(about).split()))


class Photos:
    def __init__(self, http, tmdb_token=''):
        self.http, self.tmdb_token, self.kept = http, tmdb_token, {}

    async def get(self, url, **kw):
        async with asyncio.timeout(4), self.http.get(url, **kw) as r:
            if r.status == 404: return None
            r.raise_for_status()
            return await r.json(content_type=None)

    async def find(self, person):
        """-> the address of a photo, or ''."""
        if person.get('who'): return person['who'].get('photo') or ''
        key = plain(person['name']), person.get('role'), bool(person.get('regular'))
        if key not in self.kept:
            try: self.kept[key] = await self.wikipedia(person) or await self.tmdb(person) or ''
            except Exception as e:                            # a card without a photo is fine; try again next time
                log.warning('no photo of %s: %s', person['name'], type(e).__name__)
                return ''
        return self.kept[key]

    async def wikipedia(self, person):
        d = await self.get(URL(WIKIPEDIA + quote(person['name'].replace(' ', '_'), safe=''), encoded=True))
        if not d or d.get('type') != 'standard' or not d.get('thumbnail'): return ''
        # Other names lead to the right page too ("Ryan Letourneau" to Northernlion), but some lead to a company or a show.
        if not all(w in plain(d['title'] + ' ' + d.get('extract', '')).split() for w in plain(person['name']).split()): return ''
        address = d['thumbnail']['source']
        if re.search(r'\.svg|logo|signature|_sig\b', address, re.I): return ''      # a drawing, not a face
        return address if fits(person, d.get('description') or '') else ''

    async def tmdb(self, person):
        if not self.tmdb_token: return ''
        long = self.tmdb_token.count('.') == 2
        ask = {'headers': {'Authorization': 'Bearer ' + self.tmdb_token}} if long else {}
        key = {} if long else {'api_key': self.tmdb_token}
        found = (await self.get(f'{TMDB}/search/person', params={'query': person['name'], **key}, **ask) or {}).get('results', [])
        same = [p for p in found if plain(p['name']) == plain(person['name'])]
        one = same if same else found                         # with another name, it has to be the only one found, and to list this name
        if len(one) != 1 or not one[0].get('profile_path'): return ''
        about = await self.get(f"{TMDB}/person/{one[0]['id']}", params=key, **ask) or {}
        if not same and plain(person['name']) not in map(plain, about.get('also_known_as') or []): return ''
        return TMDB_IMAGES + one[0]['profile_path'] if fits(person, about.get('biography') or '') else ''

    async def load(self, address):
        """-> the photo itself, small, as a data: address. The TV then needs nothing from the internet. '' if that fails."""
        try:
            async with asyncio.timeout(8), self.http.get(URL(address, encoded=True)) as r:
                r.raise_for_status()
                data = await r.read()
            return await asyncio.to_thread(shrink, data)
        except Exception as e:
            log.warning('photo not loaded: %s', type(e).__name__)
            return ''


def shrink(data):
    im = Image.open(io.BytesIO(data)).convert('RGB')
    im.thumbnail(SIZE if im.width < im.height else (SIZE[1], SIZE[1]))
    out = io.BytesIO()
    im.save(out, 'JPEG', quality=82)
    return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode()
