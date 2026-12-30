"""X-ray for the TV. See README.md.

    python -m xray                                     wait for MQTT messages (what the Home Assistant app does)
    python -m xray --image frame.jpg --title "..."     one picture from a file, printed; needs only a Gemini key
"""
import argparse, asyncio, json, logging, os, pathlib, time
import aiohttp, aiomqtt
from . import feed, layout
from .cast import Cast
from .channels import Channels
from .look import Gemini
from .photos import Photos
from .still import Still
from .titles import understand

log = logging.getLogger('xray')
PAGE = (pathlib.Path(__file__).parent / 'layer.html').read_text()
DEFAULTS = {'gemini_key': '', 'gemini_model': 'gemini-helium', 'thinking': 'low', 'tmdb_token': '', 'feed': '',
            'overlay_topic': 'lgoverlay/living_room', 'topic': 'tvxray/living_room', 'minutes_on_screen': 5, 'show_photos': True,
            'mqtt_host': '', 'mqtt_port': 1883, 'mqtt_username': '', 'mqtt_password': '', 'gemini_url': ''}


def settings():
    """The app's options in Home Assistant; elsewhere XRAY_... variables, or a .env file beside the project."""
    s = dict(DEFAULTS)
    options, env = pathlib.Path('/data/options.json'), pathlib.Path(__file__).resolve().parents[2] / '.env'
    found = dict(os.environ)
    if env.exists():
        for line in env.read_text().splitlines():
            k, eq, v = line.partition('=')
            if eq and not k.strip().startswith('#'): found.setdefault(k.strip(), v.strip().strip('"\''))
    s.update({k: found['XRAY_' + k.upper()] for k in s if 'XRAY_' + k.upper() in found})
    if options.exists(): s.update({k: v for k, v in json.loads(options.read_text()).items() if v not in (None, '')})
    s['feed'] = s['feed'].rstrip('/')
    s['show_photos'] = str(s['show_photos']).lower() not in ('false', '0', 'no', 'off')
    return s


async def broker(http, s):
    """Home Assistant tells its apps how to reach its own broker."""
    if s['mqtt_host'] or not os.environ.get('SUPERVISOR_TOKEN'): return
    async with http.get('http://supervisor/services/mqtt', headers={'Authorization': 'Bearer ' + os.environ['SUPERVISOR_TOKEN']}) as r:
        r.raise_for_status()
        d = (await r.json())['data']
    s.update(mqtt_host=d['host'], mqtt_port=d['port'], mqtt_username=d.get('username') or '', mqtt_password=d.get('password') or '')


class Xray:
    def __init__(self, s, http, watching=feed.watching):
        self.s, self.watching = s, watching
        self.cast = Cast(http, s['tmdb_token'])
        self.gemini = Gemini(http, s['gemini_key'], s['gemini_model'], s['thinking'], **({'url': s['gemini_url']} if s['gemini_url'] else {}))
        self.channels = Channels(self.gemini)
        self.photos = Photos(http, s['tmdb_token']) if s['show_photos'] else None
        self.http = http

    async def find(self, what):
        """Everything there is to know before looking. Adds to `what`; -> the cast, or None."""
        cast = await self.cast.find(what)
        if cast: what['description'] = cast.get('description', '')
        if what['kind'] == 'channel': what['regulars'] = await self.channels.regulars(what)
        return cast

    async def people(self, images, what, finding=None):
        cast = await (finding or self.find(what))
        log.info('%s "%s" S%s E%s: %s in the cast, %s characters of description, %s regulars', what['kind'], what['title'], what['season'], what['episode'],
                 len(cast['people']) if cast else 'nobody', len(what['description']), len(what['regulars']))
        found = await self.gemini.ask(images, what, cast)
        title = cast['name'] if cast else what['title']
        known, addresses = await asyncio.gather(
            asyncio.gather(*(self.cast.known_for(p['who'], title) if p['who'] else asyncio.sleep(0, []) for p in found)),
            asyncio.gather(*(self.photos.find(p) if self.photos and p['name'] else asyncio.sleep(0, '') for p in found)))
        return [{**p, 'known': k, 'photo': a} for p, k, a in zip(found, known, addresses)]

    async def add_photos(self, cards, show):
        """Sent after the cards, each as soon as it is there, so that names never wait for them. '' tells the page to do without."""
        async def one(i, address): await show({'state': 'photo', 'card': i, 'photo': await self.photos.load(address)})
        await asyncio.gather(*(one(i, c['photo']) for i, c in enumerate(cards) if c['photo']))

    async def left(self, shot, still, seconds):
        """Watches for that long. -> True as soon as the paused picture has gone, seen twice in a row: the first may be a passing notification."""
        end, gone = time.monotonic() + seconds, 0
        while True:
            try: gone = 0 if still(await shot()) else gone + 1
            except Exception as e:                            # the names can stay: playing again still ends them
                log.warning('no longer watching the picture: %s', e or type(e).__name__)
                return False
            if gone == 2: return True
            if not gone and time.monotonic() >= end: return False
            await asyncio.sleep(1)

    async def run(self, now, show):
        """now: what is playing. show(data): sends to the page on the TV."""
        t = time.monotonic()
        took = lambda: round(time.monotonic() - t, 1)
        what = understand(now)
        cast, photos = asyncio.create_task(self.find(what)), None
        try:
            if not self.s['feed']: raise RuntimeError('No TV feed set yet')
            async with self.watching(self.http, self.s['feed']) as shot:
                images = []
                if now.get('state') == 'playing':             # Home Assistant pauses it 1.2 s after asking
                    images.append(await shot())
                    await asyncio.sleep(2)
                images.append(await shot())
                log.info('%s pictures after %s s', len(images), took())
                await show({'state': 'looking'})              # only now, or it would be in the picture
                people = await self.people(images, what, cast)
                cards = layout.place(people)
                log.info('%s people, %s named, after %s s', len(people), len(cards), took())
                if not cards: return await show({'state': 'note', 'text': 'Nobody I can name here'})
                still = Still(images[-1], layout.uncovered(people, cards))
                if await self.left(shot, still, 0): return await show({'state': 'clear'})
                await show({'state': 'people', 'people': [{**c, 'photo': bool(c['photo'])} for c in cards]})
                photos = asyncio.create_task(self.add_photos(cards, show))
                if await self.left(shot, still, float(self.s['minutes_on_screen']) * 60 - took()):
                    log.info('the picture has gone, after %s s', took())
                    await show({'state': 'clear'})
        except asyncio.CancelledError: raise
        except Exception as e:
            log.exception('failed')
            text = str(e) if isinstance(e, RuntimeError) else 'The TV feed did not answer' if isinstance(e, (TimeoutError, aiohttp.ClientError)) else 'Something went wrong'
            await show({'state': 'note', 'text': 'X-ray: ' + text})
        finally:
            cast.cancel()
            if photos: photos.cancel()


async def serve(s, http, **kw):
    xray, topic, layer = Xray(s, http, **kw), s['topic'], s['overlay_topic'] + '/layer/xray'
    job = None
    while True:
        try:
            async with aiomqtt.Client(s['mqtt_host'], int(s['mqtt_port']), username=s['mqtt_username'] or None, password=s['mqtt_password'] or None,
                                      will=aiomqtt.Will(topic + '/status', 'offline', qos=1, retain=True)) as mqtt:
                shown = False

                async def show(data): await mqtt.publish(layer + '/data', json.dumps(data), qos=1)

                async def start(now):
                    nonlocal shown
                    # Not retained: after a restart of the TV the old names should not return. ttl: nor outlive this program.
                    await mqtt.publish(layer, json.dumps({'html': PAGE, 'ttl': int(float(s['minutes_on_screen']) * 60)}), qos=1)
                    await show({'state': 'clear'})
                    shown = True
                    await xray.run(now, show)

                async def stop():
                    nonlocal shown
                    if job and not job.done():
                        job.cancel()
                        await asyncio.gather(job, return_exceptions=True)
                    if shown:
                        shown = False
                        await show({'state': 'clear'})
                        await asyncio.sleep(.5)               # the fade
                        await mqtt.publish(layer, '', qos=1)

                try:
                    await mqtt.subscribe(topic + '/start', qos=1)
                    await mqtt.subscribe(topic + '/stop', qos=1)
                    await mqtt.publish(topic + '/status', 'online', qos=1, retain=True)
                    log.info('ready on %s', topic)
                    async for m in mqtt.messages:
                        if m.retain: continue                 # an old request
                        await stop()
                        if m.topic.matches(topic + '/start'):
                            try: now = json.loads(m.payload or b'{}')
                            except ValueError: now = {}
                            job = asyncio.create_task(start(now if isinstance(now, dict) else {}))
                finally:
                    if job: job.cancel()
        except aiomqtt.MqttError as e:
            log.warning('broker: %s; trying again in 5 s', e)
            await asyncio.sleep(5)


async def main():
    ask = argparse.ArgumentParser(description='Names the people on the TV.')
    ask.add_argument('--image', action='append', help='a picture to look at, instead of the TV; twice for before and after the pause')
    for k in ('app', 'title', 'artist', 'series', 'season', 'episode', 'duration'): ask.add_argument('--' + k, default='')
    a = ask.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s: %(message)s')
    logging.getLogger('aiortc').setLevel(logging.WARNING)
    logging.getLogger('aioice').setLevel(logging.WARNING)
    s = settings()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45), headers={'User-Agent': 'tv-xray'}) as http:
        if a.image:
            found = await Xray(s, http).people([pathlib.Path(i).read_bytes() for i in a.image], understand(vars(a)))
            return print(json.dumps(layout.place(found), indent=1, ensure_ascii=False))
        await broker(http, s)
        if not s['mqtt_host']: raise SystemExit('No broker: set XRAY_MQTT_HOST, or run it as a Home Assistant app.')
        await serve(s, http)


if __name__ == '__main__':
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
