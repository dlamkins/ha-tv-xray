"""The description of the YouTube video that is playing: it often names or links the people in it.

It reads YouTube's public pages, as the Apple TV gives a title and a channel but no video ID. If YouTube changes them, X-ray goes on without.
"""
import asyncio, json, logging, re
from .titles import alike

log = logging.getLogger('xray.youtube')
SITE = 'https://www.youtube.com'
HEADERS = {'User-Agent': 'Mozilla/5.0', 'Accept-Language': 'en-US'}


def field(page, name):
    m = re.search(r'"%s":("(?:[^"\\]|\\.)*")' % name, page)
    return json.loads(m[1]) if m else ''


def matches(page, what):
    """Titles are reused, so the length or the channel has to agree as well."""
    if alike(field(page, 'title'), what['title']) < .8: return False
    seconds = field(page, 'lengthSeconds')
    same_length = what['duration'] and seconds.isdigit() and abs(int(seconds) - what['duration']) <= 2
    return bool(same_length or alike(field(page, 'author'), what['channel']) > .8)


async def description(http, what):
    async def get(path, **params):
        async with http.get(SITE + path, params=params, headers=HEADERS) as r:
            r.raise_for_status()
            return await r.text()
    if not what['title']: return ''
    try:
        async with asyncio.timeout(8):
            results = await get('/results', search_query=f"{what['title']} {what['channel']}")
            ids = list(dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', results)))[:2]
            for page in await asyncio.gather(*(get('/watch', v=i) for i in ids)):
                if matches(page, what): return field(page, 'shortDescription')[:2000]
    except Exception as e: log.warning('no description: %s', type(e).__name__)
    return ''
