# TV X-ray

Pauses the Apple TV and puts names beside the people on the screen, through [LGOverlay](https://github.com/dlamkins/LGOverlay), a separate app on an LG TV that draws web pages over the picture. Playing again takes them away.
So does leaving the paused picture, such as for the home screen: while names are up, the app compares the places where the faces were about once a second,
and clears the names when two checks in a row no longer match (`still.py`).

It needs [LGOverlay](https://github.com/dlamkins/LGOverlay) and [LGMirror](https://github.com/dlamkins/LGMirror) on the same TV, an Apple TV in Home Assistant, and an MQTT broker.

    script.tv_xray ── MQTT ──> this app ── WebRTC ──> LGMirror on the TV: a picture before the pause and one after
                                  ├── TVmaze or TMDB: the cast
                                  ├── Gemini: which character is where
                                  └── MQTT ──> LGOverlay, layer "xray"

## Where names come from

| Playing | Names |
| --- | --- |
| An episode | The show's published cast and that episode's guests, from TVmaze. Gemini picks the character; the actor comes from the list. |
| A film | The same, from TMDB (needs its free key). The length tells remakes apart. |
| YouTube, Twitch, sport, live television, anything not found | Gemini names the public figures it knows or recognizes, with the channel, title and words on the screen to go by. The first time it meets a channel it searches the web for who appears on it and how to tell them apart, and remembers that for a month (`.channels.json`). For YouTube it also reads the video's description from its public page. |

A name that the cast, channel, title, words on the screen or a channel regular's published looks don't back up (`look.py` checks) says **AI guess, not confirmed** on its card.
That also goes for someone in a show who isn't in its cast list. A `?` after a name means it is backed up, but Gemini was only fairly sure who is who.
Someone gets no card if Gemini calls its own answer unlikely, or takes them for a private person such as a passer-by.

## Photos

A card shows a photo of the person if there is one. For an actor it is the one in the cast list, so for a cartoon you see who does the voice.
Anyone else is looked up by name on Wikipedia, then TMDB (with its key), and gets a photo only if the person found fits.
Turn `show_photos` off in the app's configuration for cards without photos.

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Install

1. [![Show TV X-ray in Home Assistant](https://my.home-assistant.io/badges/supervisor_app.svg)](https://my.home-assistant.io/redirect/supervisor_app/?app=67d908e6_tv_xray&repository_url=https%3A%2F%2Fgithub.com%2Fdlamkins%2Fha-tv-xray)

   Agree to add the repository, then press **Install**. Home Assistant builds it itself, which can take a few minutes.
   If the button doesn't work: app store → ⋮ → Repositories → `https://github.com/dlamkins/ha-tv-xray`.
2. In its **Configuration** tab set:
   - `gemini_key`: from https://aistudio.google.com
   - `feed`: LGMirror's address, such as `http://TV-ADDRESS:47991`
   - `tmdb_token`: free, only for films, from https://www.themoviedb.org/settings/api
3. Start it. Its log says `ready on tvxray/living_room`. It gets the MQTT login from Home Assistant itself.
4. Add `homeassistant/tv_xray.yaml` and run `script.tv_xray`, from a button or remote.

To publish an update, raise `version` in `tv_xray/config.yaml` and push.

Use a paid Gemini project: an answer takes 2 to 5 s (about 9 s for a new channel). On the free tier it took 33 to 40 s or failed, and web search was blocked.

Each press sends one or two pictures of the screen to Google, with the title and cast. On Gemini's free tier Google may use them to improve its products.
At `gemini-helium`'s listed price ($1.50 in, $7.50 out per million tokens, December 2026) a picture cost about 0.6 cents, so a press with two about 1 cent. A new channel's web search is extra: 5,000 a month are free. The log has the real token counts.

## Trying it without Home Assistant

Keys go in `.env` beside this file (git-ignored): `XRAY_GEMINI_KEY=…`, `XRAY_TMDB_TOKEN=…`, `XRAY_FEED=…`. One picture from a file:

    cd tv_xray
    uv run --no-project --python 3.13 --with-requirements requirements.txt python -m xray --image frame.jpg --app Disney+ --title "Star Wars Rebels" --artist "S2:E14 Legends of the Lasat"

## MQTT

`tvxray/living_room/start` with `state`, `app`, `title`, `artist`, `series`, `season`, `episode`, `duration` (all optional), `…/stop`, and `…/status` (`online`/`offline`, retained).

## Tests

    uv run --no-project --python 3.13 --with-requirements tv_xray/requirements.txt python -m unittest discover -s test
    PATH=/opt/homebrew/sbin:$PATH uv run --no-project --python 3.13 --with playwright --with-requirements tv_xray/requirements.txt python test/e2e.py
