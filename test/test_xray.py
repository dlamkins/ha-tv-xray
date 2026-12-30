"""The parts without a network. uv run --no-project --with-requirements tv_xray/requirements.txt python -m unittest discover -s test"""
import io, json, pathlib, sys, tempfile, unittest
from PIL import Image, ImageDraw
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tv_xray'))
from xray.channels import Channels
from xray.layout import H, W, overlap, place, uncovered
from xray.look import check, prompt
from xray.photos import Photos, fits, shrink
from xray.still import Still
from xray.youtube import matches
from xray.titles import pick_episode, understand

CAST = {'name': 'Show', 'people': [{'actor': 'A. Actor', 'character': 'The Fox', 'voice': True, 'id': 1, 'from': 'tvmaze'},
                                   {'actor': 'B. Actor', 'character': 'Sam', 'voice': False, 'id': 2, 'from': 'tvmaze'}]}


def person(**k): return {'face': [100, 100, 300, 200], 'cast': -1, 'name': '', 'clue': 'none', 'quote': '', 'role': '', 'sure': 'high', **k}


class Titles(unittest.TestCase):
    def test_disney(self):
        w = understand({'app': 'Disney+', 'title': 'Star Wars Rebels', 'artist': 'S2:E14 Legends of the Lasat', 'duration': 1431})
        self.assertEqual((w['kind'], w['title'], w['season'], w['episode'], w['episode_name']), ('show', 'Star Wars Rebels', 2, 14, 'Legends of the Lasat'))
    def test_series_attribute(self):
        w = understand({'app': 'Plex', 'title': 'Pilot', 'series': 'Some Show', 'season': 1, 'episode': 1})
        self.assertEqual((w['kind'], w['title'], w['episode_name'], w['season']), ('show', 'Some Show', 'Pilot', 1))
    def test_episode_in_title(self):
        w = understand({'app': 'Hulu', 'title': 'Some Show - S01E02 - The Second'})
        self.assertEqual((w['title'], w['season'], w['episode'], w['episode_name']), ('Some Show', 1, 2, 'The Second'))
    def test_others(self):
        # A video about a show is not the show.
        self.assertEqual(understand({'app': 'YouTube', 'title': '107 Details in Axe and Grind (S6E6)', 'artist': 'Better Watch TV'})['kind'], 'channel')
        self.assertEqual(understand({'app': 'ESPN', 'title': 'Kings vs. Canucks'})['kind'], 'live')
        self.assertEqual(understand({'app': 'Netflix', 'title': 'A Film'})['kind'], 'film')
        self.assertEqual(understand({})['kind'], 'unknown')
    def test_name_before_number(self):
        e = [{'season': 2, 'number': 13, 'name': 'Legends of the Lasat'}, {'season': 2, 'number': 14, 'name': 'The Call'}]
        self.assertEqual(pick_episode(e, 2, 14, 'Legends of the Lasat')['number'], 13)
        self.assertEqual(pick_episode(e, 2, 14, '')['name'], 'The Call')
        self.assertIsNone(pick_episode(e, 9, 9, 'Nope'))


class Look(unittest.TestCase):
    tube = understand({'app': 'YouTube', 'title': 'I visit Jane Roe', 'artist': 'MattKC'})
    def names(self, people, what=None, cast=None): return [p['name'] for p in check({'people': people}, what or self.tube, cast) if p['name']]
    def test_cast(self):
        got = check({'people': [person(cast=0, clue='cast'), person(cast=1, clue='cast', sure='medium')]}, self.tube, CAST)
        self.assertEqual([(p['name'], p['role'], p['maybe']) for p in got], [('A. Actor', 'voice of The Fox', False), ('B. Actor', 'as Sam', True)])
    def test_cast_refuses(self):
        self.assertEqual(self.names([person(cast=9, clue='cast'), person(name='Somebody', clue='cast'), person(cast=0, clue='cast', sure='low'),
                                     person(cast=1, clue='cast'), person(cast=1, clue='cast')], cast=CAST), ['B. Actor'])
    def test_clues(self):
        self.assertEqual(self.names([person(name='Matt', clue='channel'), person(name='Jane Roe', clue='title'),
                                     person(name='Kim Poe', clue='on_screen_text', quote='KIM POE, baker')]), ['Matt', 'Jane Roe', 'Kim Poe'])
    def test_confirmed_or_not(self):
        def one(cast=None, **k): return check({'people': [person(**k)]}, self.tube, cast)[0]
        self.assertFalse(one(name='Matt', clue='channel')['unconfirmed'])
        # A clue that doesn't hold the name confirms nothing, whatever Gemini says.
        for k in ({'clue': 'recognized'}, {'clue': 'none'}, {'clue': 'channel'}, {'clue': 'on_screen_text', 'quote': 'SUBSCRIBE'}):
            self.assertTrue(one(name='Famous Face', **k)['unconfirmed'], k)
        self.assertTrue(one(CAST, name='Surprise Cameo', clue='recognized')['unconfirmed'])
    def test_left_unnamed(self):
        self.assertEqual(self.names([person(), person(name='Wild Guess', clue='recognized', sure='low'), person(name=' ', clue='recognized')]), [])
    def test_bad_boxes(self):
        self.assertEqual(self.names([person(name='Matt', clue='channel', face=[1, 2]), person(name='Matt', clue='channel', face=[5, 5, 5, 5])]), [])
    def test_prompt(self):
        self.assertIn('0. The Fox (played by A. Actor)', prompt(self.tube, CAST, 2))
        self.assertIn('Channel: MattKC', prompt(self.tube, None, 1))
        for cast in (CAST, None): self.assertIn('private people', prompt(self.tube, cast, 1))

    def test_description(self):
        what = {**self.tube, 'description': 'The hosts\nLando: https://example.com/Professor_Lando'}
        self.assertIn('Professor_Lando', prompt(what, None, 1))
        # Listed, but the list doesn't say which of them this is.
        self.assertTrue(check({'people': [person(name='Lando', clue='description')]}, what, None)[0]['unconfirmed'])
    def test_regulars(self):
        what = {**self.tube, 'regulars': [{'name': 'Professor Lando', 'role': 'host', 'looks': 'glasses'}, {'name': 'Connor', 'role': 'host', 'looks': ''}]}
        self.assertIn('Professor Lando, host. Looks: glasses', prompt(what, None, 1))
        got = check({'people': [person(name='Lando', clue='regulars'), person(name='Connor', clue='regulars'), person(name='Kim', clue='regulars')]}, what, None)
        self.assertEqual([p['unconfirmed'] for p in got], [False, True, True])
    def test_right_video(self):
        what = {'title': 'A Video', 'channel': 'Chan', 'duration': 100}
        page = lambda t, a, n: json.dumps({'title': t, 'author': a, 'lengthSeconds': n}).replace('": "', '":"')
        self.assertTrue(matches(page('A Video', 'Other', '101'), what))
        self.assertTrue(matches(page('A Video', 'Chan', '500'), what))
        self.assertFalse(matches(page('A Video', 'Other', '500'), what))
        self.assertFalse(matches(page('Unrelated', 'Chan', '100'), what))
        self.assertFalse(matches('nothing', what))



class Remember(unittest.IsolatedAsyncioTestCase):
    async def test_asks_once(self):
        class Fake:
            asked = 0
            async def regulars(self, what):
                self.asked += 1
                if self.asked == 1: raise RuntimeError('busy')
                return [{'name': 'X', 'role': '', 'looks': ''}]
        with tempfile.TemporaryDirectory() as d:
            g, path, what = Fake(), pathlib.Path(d) / 'c.json', understand({'app': 'YouTube', 'title': 'A', 'artist': 'Chan'})
            c = Channels(g, path)
            self.assertEqual(await c.regulars(what), [])                     # a failure isn't remembered
            self.assertEqual((await c.regulars(what))[0]['name'], 'X')
            self.assertEqual((await Channels(g, path).regulars(what))[0]['name'], 'X')
            self.assertEqual(g.asked, 2)


class Layout(unittest.TestCase):
    def test_no_overlaps(self):
        for n in range(1, 7):
            people = [{'name': 'A Rather Long Name', 'role': 'as Somebody Important', 'known': ['One Thing', 'Another Longer Thing'],
                       'face': [.02 + i * .16, .3, .13 + i * .16, .55]} for i in range(n)]
            cards = place(people)
            rects = [(c['x'], c['y'], c['x'] + c['w'], c['y'] + c['h']) for c in cards]
            for i, r in enumerate(rects):
                self.assertTrue(r[0] >= 0 and r[1] >= 0 and r[2] <= W and r[3] <= H)
                self.assertFalse(any(overlap(r, o) for o in rects[i + 1:]), n)
                self.assertFalse(any(overlap(r, c['face']) for c in cards), n)

    def test_keeps_off_unnamed(self):
        faces = [[.61, .24, .74, .53], [.85, .39, .92, .54]]
        cards = place([{'name': 'Jim Somebody', 'role': 'voice of Somebody', 'known': ['One Longer Title', 'Another Longer Title'], 'face': faces[0]}, {'name': '', 'face': faces[1]}])
        self.assertEqual(len(cards), 1)
        c = cards[0]
        for f in faces: self.assertFalse(overlap((c['x'], c['y'], c['x'] + c['w'], c['y'] + c['h']), (f[0] * W, f[1] * H, f[2] * W, f[3] * H)))

    def test_uncovered(self):
        people = [{'face': [.1, .1, .2, .3]}, {'face': [.6, .1, .7, .3]}]
        self.assertEqual(uncovered(people, [{'x': 1200, 'y': 100, 'w': 300, 'h': 100}]), [people[0]['face']])


class Photo(unittest.IsolatedAsyncioTestCase):
    def test_fits(self):
        regular = {'regular': True, 'role': 'co-host'}
        for about in ('Canadian YouTuber (born 1986)', 'American online streamer', 'Canadian internet personality'): self.assertTrue(fits(regular, about), about)
        for about in ('Mercenary and spy in feudal Japan', 'Canadian entertainment company', 'English footballer', ''): self.assertFalse(fits(regular, about), about)
        self.assertTrue(fits({'regular': True, 'role': 'comedian and host'}, 'American television host and comedian'))
        self.assertTrue(fits({'role': 'guest'}, 'English footballer (born 1990)'))
        self.assertFalse(fits({'role': 'guest'}, '"Roe v. Wade" plaintiff (1947-2017)'))

    async def find(self, answers, token='', **person):
        p = Photos(None, token)
        async def get(url, **kw): return next((a for part, a in answers.items() if part in str(url)), None)
        p.get = get
        return await p.find({'who': None, 'role': 'host', **person})

    async def test_cast_photo_needs_no_search(self):
        self.assertEqual(await self.find({}, name='A', who={'photo': 'http://x/a.jpg'}), 'http://x/a.jpg')
        self.assertEqual(await self.find({}, name='A', who={'photo': ''}), '')

    async def test_wikipedia(self):
        page = {'type': 'standard', 'title': 'Northernlion', 'extract': 'Ryan Gary Letourneau, better known as Northernlion, is', 'description': 'Canadian internet personality', 'thumbnail': {'source': 'u'}}
        ask = lambda name, **k: self.find({'wikipedia': {**page, **k}}, name=name, regular=True)
        self.assertEqual(await ask('Northernlion'), 'u')
        self.assertEqual(await ask('Ryan Letourneau'), 'u')
        self.assertEqual(await ask('Somebody Else'), '')
        self.assertEqual(await ask('Northernlion', type='disambiguation'), '')
        self.assertEqual(await ask('Northernlion', thumbnail=None), '')
        self.assertEqual(await ask('Northernlion', thumbnail={'source': 'https://x/330px-Northernlion_sig.svg.png'}), '')

    async def test_tmdb_only_if_one_person_has_the_name(self):
        def answers(n): return {'search/person': {'results': [{'id': 1, 'name': 'Jo Roe', 'profile_path': '/j.jpg'}] * n}, 'person/1': {'biography': 'Jo Roe is a streamer.'}}
        self.assertTrue((await self.find(answers(1), 't', name='Jo Roe')).endswith('/j.jpg'))
        self.assertEqual(await self.find(answers(2), 't', name='Jo Roe'), '')
        self.assertEqual(await self.find(answers(1), name='Jo Roe'), '')

    async def test_tmdb_by_another_name(self):
        def answers(*names): return {'search/person': {'results': [{'id': 1, 'name': 'Ryan Roe', 'profile_path': '/r.jpg'}]}, 'person/1': {'biography': 'A streamer.', 'also_known_as': list(names)}}
        self.assertTrue(await self.find(answers('RoeLion'), 't', name='RoeLion'))
        self.assertEqual(await self.find(answers('Other'), 't', name='RoeLion'), '')

    def test_shrink(self):
        out = io.BytesIO()
        Image.new('RGBA', (900, 1400), (9, 99, 200, 255)).save(out, 'PNG')
        self.assertTrue(shrink(out.getvalue()).startswith('data:image/jpeg;base64,') and len(shrink(out.getvalue())) < 40000)

    def test_card_makes_room(self):
        p = {'name': 'A Name', 'face': [.4, .4, .5, .6]}
        plain, photo = place([p])[0], place([{**p, 'photo': 'u'}])[0]
        self.assertEqual(photo['w'] - plain['w'], 104)
        self.assertGreaterEqual(photo['h'], 118)


class Paused(unittest.TestCase):
    A, B = [.1, .2, .3, .7], [.6, .2, .8, .7]

    def picture(self, *faces, light=1.0, cover=None, back=60):
        im = Image.new('RGB', (960, 540), (back,) * 3)
        d = ImageDraw.Draw(im)
        for x0, y0, x1, y1 in faces:
            x0, y0, x1, y1 = x0 * 960, y0 * 540, x1 * 960, y1 * 540
            d.ellipse((x0, y0, x1, y1), fill=(200, 160, 130))
            for x in (.3, .7): d.ellipse((x0 + (x1 - x0) * x - 9, y0 + 90, x0 + (x1 - x0) * x + 9, y0 + 108), fill=(20, 20, 20))
        if cover: d.rectangle([v * (960, 540)[i % 2] for i, v in enumerate(cover)], fill=(10, 10, 10))
        out = io.BytesIO()
        im.point(lambda v: v * light).save(out, 'JPEG')
        return out.getvalue()

    def test_stays(self):
        still = Still(self.picture(self.A, self.B), [self.A, self.B])
        self.assertTrue(still(self.picture(self.A, self.B)))
        self.assertTrue(still(self.picture(self.A, self.B, light=.4)))           # the player dims it
        self.assertTrue(still(self.picture(self.A, self.B, cover=self.A)))       # something over one of two

    def test_gone(self):
        still = Still(self.picture(self.A), [self.A])
        self.assertFalse(still(self.picture()))
        self.assertFalse(still(self.picture(back=0)))
        self.assertFalse(still(self.picture([.18, .2, .38, .7])))                # moved

    def test_nothing_to_compare(self):
        self.assertTrue(Still(self.picture(), [self.A])(self.picture(self.B)))
        self.assertTrue(Still(self.picture(), [])(self.picture(self.B)))


if __name__ == '__main__': unittest.main()
