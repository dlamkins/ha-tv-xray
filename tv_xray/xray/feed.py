"""Still pictures from LGMirror's WebRTC feed of the TV."""
import asyncio, contextlib, io, json, time
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.sdp import candidate_from_sdp


@contextlib.asynccontextmanager
async def watching(http, feed):
    """Yields shot(): the newest frame as a JPEG. The first frames of the feed are blurred, so they are skipped."""
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    pc.addTransceiver('video', direction='recvonly')
    track = asyncio.get_running_loop().create_future()
    pc.on('track', lambda t: None if track.done() else track.set_result(t))
    latest, jobs = {'n': 0, 'frame': None, 'at': 0}, []

    async def signals(ws):
        async for m in ws:
            d = json.loads(m.data)
            if d['type'] == 'answer': await pc.setRemoteDescription(RTCSessionDescription(d['sdp'], 'answer'))
            elif d['type'] == 'candidate' and d.get('candidate'):
                c = candidate_from_sdp(d['candidate'].split(':', 1)[1])
                c.sdpMid = d.get('mid')
                await pc.addIceCandidate(c)
            elif d['type'] == 'full':
                if not track.done(): track.set_exception(RuntimeError('The TV feed has four viewers already'))

    async def frames():
        t = await track
        while True: latest.update(frame=await t.recv(), n=latest['n'] + 1, at=time.monotonic())

    async def shot(sharp=20):
        """20 frames is about 1.1 s after connecting."""
        async with asyncio.timeout(10):
            before = latest['at']
            while latest['n'] < sharp or latest['at'] == before:
                for j in jobs:
                    if j.done() and j.exception(): raise j.exception()
                await asyncio.sleep(.02)
        out = io.BytesIO()
        latest['frame'].to_image().save(out, 'JPEG', quality=88)
        return out.getvalue()

    try:
        async with http.ws_connect(feed.replace('http', 'ws', 1) + '/signaling', origin=feed) as ws:
            await pc.setLocalDescription(await pc.createOffer())
            await ws.send_json({'type': 'offer', 'sdp': pc.localDescription.sdp})
            jobs += [asyncio.create_task(signals(ws)), asyncio.create_task(frames())]
            yield shot
    finally:
        for j in jobs: j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await pc.close()
