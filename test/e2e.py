"""The service, a real Mosquitto and the LGOverlay app in desktop Chrome, with a made-up picture and a stand-in for Gemini.
The cast comes from TVmaze itself, so it needs the internet. Its three parts run side by side, about 15 s. Screenshots go to shots/.

    PATH=/opt/homebrew/sbin:$PATH uv run --no-project --python 3.13 --with playwright --with-requirements tv_xray/requirements.txt python test/e2e.py
"""
import asyncio, atexit, contextlib, io, json, pathlib, shutil, socket, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
import aiohttp, aiomqtt
from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import Error, async_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
OVERLAY = ROOT.parent / 'LGOverlay' / 'app'
sys.path.insert(0, str(ROOT / 'tv_xray'))
from xray import channels, photos
from xray.__main__ import DEFAULTS, serve
PARTS = ['names', 'watching', 'video']
PART = sys.argv[1] if len(sys.argv) > 1 else ''
MQTT, WS, AI = (n + (PARTS.index(PART) if PART else 0) for n in (18831, 18841, 18851))
HEADS = [(420, 300, 640, 600), (1180, 260, 1420, 570), (1640, 420, 1760, 580)]
failed = []


def ok(name, good, why=''):
    print('PASS' if good else 'FAIL', name, '' if good else why, flush=True)
    if not good: failed.append(name)


def picture(heads=HEADS):
    im = Image.new('RGB', (1920, 1080), (70, 96, 110))
    d = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in heads:
        d.rounded_rectangle((x0 - 90, y1 - 20, x1 + 90, 1080), 80, fill=(60, 50, 70))
        d.ellipse((x0, y0, x1, y1), fill=(200, 160, 130))
    out = io.BytesIO()
    im.save(out, 'JPEG')
    return out.getvalue()


async def main():
    for port in (MQTT, WS, AI):
        with socket.socket() as c:
            if c.connect_ex(('127.0.0.1', port)) == 0: sys.exit(f'port {port} is in use')
    work = pathlib.Path(tempfile.mkdtemp(prefix='tvxray-'))
    atexit.register(shutil.rmtree, work, True)
    shutil.copytree(OVERLAY, work / 'app', ignore=shutil.ignore_patterns('config.js'))
    (work / 'app/config.js').write_text(f"window.LGOVERLAY_CONFIG = {{ mqttUrl: 'ws://127.0.0.1:{WS}' }};")
    (work / 'm.conf').write_text(f'listener {MQTT} 127.0.0.1\nlistener {WS} 127.0.0.1\nprotocol websockets\nallow_anonymous true\n')
    m = subprocess.Popen(['mosquitto', '-c', work / 'm.conf'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    atexit.register(m.kill)

    tv = {'heads': HEADS}
    asked, answer = [], {'status': 200, 'people': [], 'wait': .8}
    async def gemini(request):
        asked.append((await request.json(), dict(request.headers)))
        await asyncio.sleep(answer['wait'])
        if answer['status'] != 200: return web.json_response({'error': 'no'}, status=answer['status'])
        text = json.dumps({'people': [] if asked[-1][0].get('tools') else answer['people']})
        return web.json_response({'steps': [{'type': 'model_output', 'content': [{'type': 'text', 'text': text}]}], 'usage': {}})
    app = web.Application(client_max_size=2 ** 26)
    app.router.add_post('/ai', gemini)
    async def photo(request):
        out = io.BytesIO()
        Image.new('RGB', (300, 400), (40, 120, 200)).save(out, 'JPEG')
        await asyncio.sleep(1)
        return web.Response(body=out.getvalue(), content_type='image/jpeg')
    app.router.add_get('/photo', photo)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, '127.0.0.1', AI).start()

    @contextlib.asynccontextmanager
    async def still(http, feed):
        async def shot():
            if tv['heads'] is None: raise TimeoutError
            return picture(tv['heads'])
        yield shot

    (ROOT / 'shots').mkdir(exist_ok=True)
    (work / 'tv.jpg').write_bytes(picture())
    s = {**DEFAULTS, 'feed': 'http://made-up', 'mqtt_host': '127.0.0.1', 'mqtt_port': MQTT, 'gemini_key': 'k', 'gemini_url': f'http://127.0.0.1:{AI}/ai', 'show_photos': PART != 'watching'}
    head = lambda n: [round(HEADS[n][i] / (1080 if i in (1, 3) else 1920) * 1000) for i in (1, 0, 3, 2)]
    blank = {'cast': -1, 'name': '', 'clue': 'none', 'quote': '', 'role': '', 'sure': 'high'}
    async with aiohttp.ClientSession(headers={'User-Agent': 'tv-xray'}) as http, async_playwright() as pw:
        await asyncio.sleep(.5)
        # Not this machine's own memory of channels, and nothing kept.
        remember = channels.Channels.__init__
        channels.Channels.__init__ = lambda self, gemini: remember(self, gemini, work / 'channels.json')
        # Made-up people must not be looked up. The show's photos are real, from TVmaze.
        async def by_name(self, person):
            looked.append(person['name'])
            return {'MattKC': f'http://127.0.0.1:{AI}/photo', 'Jane Roe': f'http://127.0.0.1:{AI}/gone'}.get(person['name'], '')
        looked, photos.Photos.wikipedia = [], by_name
        job = asyncio.create_task(serve(s, http, watching=still))
        b = await pw.chromium.launch(channel='chrome')
        page = await b.new_page(viewport={'width': 1920, 'height': 1080})
        await page.goto(f'file://{work.resolve()}/app/index.html')
        await page.evaluate(f"document.documentElement.style.background = 'url(file://{work.resolve()}/tv.jpg) 0 0 / 1920px 1080px'")
        await page.wait_for_timeout(1500)
        async def done():
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            await b.close()
            await runner.cleanup()

        async with aiomqtt.Client('127.0.0.1', MQTT) as mqtt:
            tell = lambda what, data={}: mqtt.publish('tvxray/living_room/' + what, json.dumps(data), qos=1)
            async def texts(sel):
                f = next((f for f in page.frames if f != page.main_frame), None)
                try: return await f.locator(sel + ':not(.leaving)').all_inner_texts() if f else None
                except Error: return None                     # the layer was being replaced
            async def until(sel, test, seconds=12):
                end = time.time() + seconds
                while time.time() < end:
                    v = await texts(sel)
                    if test(v): return v
                    await asyncio.sleep(.05)
                return v

            guests = [{**blank, 'face': head(0), 'name': 'MattKC', 'clue': 'channel', 'role': 'host'}, {**blank, 'face': head(1), 'name': 'Jane Roe', 'clue': 'title', 'role': 'guest'}]
            tube = {'app': 'YouTube', 'title': 'I build a boat with Jane Roe', 'artist': 'MattKC', 'state': 'paused'}
            if PART == 'watching':
                answer.update(wait=1, people=guests)
                async def names_up():
                    await tell('start', tube)
                    await until('#note', lambda v: v == ['Looking…'])
                    return len(await until('.card', bool) or []) == 2
                ok('names', await names_up())
                ok('photos off: none shown, nobody looked up', await texts('.card .face') == [] and not looked, looked)
                await page.wait_for_timeout(3500)
                ok('stays while the picture does', len(await texts('.card') or []) == 2)
                tv['heads'] = []
                ok('another screen: the names go', await until('.card', lambda v: not v, 4) in ([], None))

                tv['heads'] = HEADS
                await tell('start', tube)
                await until('#note', lambda v: v == ['Looking…'])
                tv['heads'], seen = [], []
                def seeing(v):
                    seen.append(v)
                    return False
                await until('.card', seeing, 4)
                ok('left while asking: no names over another screen', not any(seen) and await texts('#note') == [], seen[-1:])

                tv['heads'] = HEADS
                ok('names again', await names_up())
                tv['heads'] = None
                await page.wait_for_timeout(3000)
                ok('the feed breaks: the names stay', len(await texts('.card') or []) == 2)
                await tell('stop')
                ok('and still go on stop', await until('.card', lambda v: not v, 2) in ([], None))
                ok('still running', not job.done())
                return await done()

            if PART == 'names':
                show = {'app': 'Disney+', 'title': 'Star Wars Rebels', 'artist': 'S2:E14 Legends of the Lasat', 'duration': 1431, 'state': 'playing'}
                answer.update(wait=1, people=[{**blank, 'face': head(0), 'cast': 0, 'clue': 'cast'}, {**blank, 'face': head(1), 'cast': 2, 'clue': 'cast', 'sure': 'medium'},
                                      {**blank, 'face': head(2)}])
                await tell('start', show)
                ok('says it is looking', await until('#note', lambda v: v == ['Looking…']) == ['Looking…'])
                await page.screenshot(path=ROOT / 'shots/looking.png')
                v = await until('.card', bool)
                ok('names from the cast, unknown person left out', v and len(v) == 2 and 'David Oyelowo' in v[0] and 'Jim Cummings ?' in v[1] and 'voice of Hondo Ohnaka' in v[1], v)
                v = await until('.card .face img', lambda v: v and len(v) == 2)
                ok('photos of the voice actors', v and len(v) == 2, v)
                ok('looking has gone', await until('#note', lambda v: not v) == [])
                await page.wait_for_timeout(900)
                await page.screenshot(path=ROOT / 'shots/show.png')
                body, headers = asked[-1]
                ok('request', headers.get('x-goog-api-key') == 'k' and body['store'] is False and [i['type'] for i in body['input']] == ['image', 'image', 'text']
                   and 'Hondo Ohnaka' in body['input'][2]['text'], body['input'][-1])
                await tell('stop')
                ok('fades on stop', await until('.card', lambda v: not v, 2) in ([], None))
                await page.wait_for_timeout(900)
                ok('layer removed', len(page.frames) == 1)
                ok('still running', not job.done())
                return await done()

            answer.update(wait=.3, people=[*guests, {**blank, 'face': head(2), 'name': 'Someone Famous', 'clue': 'recognized', 'role': 'streamer'}])
            await tell('start', tube)
            v = await until('.card', bool)
            ok('a video: a recognized person has the disclaimer', v == ['MattKC\nhost', 'Jane Roe\nguest', 'Someone Famous\nstreamer\nAI guess, not confirmed'], v)
            shape = lambda: page.frames[-1].evaluate("[...document.querySelectorAll('.card:not(.leaving)')].map(c => [c.classList.contains('photo'), !!c.querySelector('.face'), !!c.querySelector('img')])")
            ok('the names do not wait for a photo', (await shape())[0] == [True, True, False], await shape())
            await until('.card .face img', bool)
            await page.wait_for_timeout(300)
            ok('photo, one that fails, and nobody found', await shape() == [[True, True, True], [False, False, False], [False, False, False]], await shape())
            ok('already paused: one picture', [i['type'] for i in asked[-1][0]['input']] == ['image', 'text'])
            await page.wait_for_timeout(700)
            await page.screenshot(path=ROOT / 'shots/video.png')

            answer.update(wait=1)
            await tell('start', tube)
            await until('#note', bool)
            await tell('stop')
            await page.wait_for_timeout(1800)
            ok('played again while asking: nothing appears', len(page.frames) == 1)

            answer.update(status=429, wait=.1)
            await tell('start', tube)
            v = await until('#note', lambda v: v and 'quota' in v[0])
            ok('says what went wrong', v == ['X-ray: Gemini is out of quota'], v)
            answer.update(status=200, people=[])
            await tell('start', tube)
            v = await until('#note', lambda v: v and 'Nobody' in v[0])
            ok('nobody', v == ['Nobody I can name here'], v)
            await tell('start', {})
            ok('still running', not job.done())
            await done()


if not PART:
    parts = [subprocess.Popen([sys.executable, __file__, p], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for p in PARTS]
    with ThreadPoolExecutor() as pool: said = list(pool.map(lambda p: p.communicate()[0], parts))
    for name, text in zip(PARTS, said): print(f'== {name}\n{text}')
    sys.exit(any(p.returncode for p in parts))
asyncio.run(main())
print(len(failed), 'failed')
sys.exit(bool(failed))
