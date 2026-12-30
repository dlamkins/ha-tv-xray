"""Who regularly appears on a channel: one web search through Gemini, then remembered for a month."""
import json, logging, pathlib, time
from .titles import plain

log = logging.getLogger('xray.channels')
DAY = 86400


class Channels:
    def __init__(self, gemini, path=None):
        data = pathlib.Path('/data')
        self.gemini = gemini
        self.path = path or (data if data.is_dir() else pathlib.Path(__file__).resolve().parents[2]) / '.channels.json'
        try: self.kept = json.loads(self.path.read_text())
        except (OSError, ValueError): self.kept = {}

    async def regulars(self, what):
        if not what['channel']: return []
        key = plain(what['app']) + '/' + plain(what['channel'])
        old = self.kept.get(key)
        if old and time.time() - old['at'] < (30 if old['people'] else 3) * DAY: return old['people']
        try: people = await self.gemini.regulars(what)
        except Exception as e:                                # X-ray goes on without, and asks again next time
            log.warning('no regulars for %s: %s', what['channel'], e or type(e).__name__)
            return old['people'] if old else []
        self.kept[key] = {'at': time.time(), 'people': people}
        try: self.path.write_text(json.dumps(self.kept, ensure_ascii=False, indent=1))
        except OSError as e: log.warning('not saved: %s', e)
        return people
