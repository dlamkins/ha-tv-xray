"""Where each person's card goes: beside their face, off everyone's face and off the other cards. In 1920 x 1080."""
W, H, EDGE, GAP = 1920, 1080, 48, 22
PHOTO = 104, 118                                              # its width, and the least height of a card with one


def size(p):
    known = 'Also in ' + ', '.join(p['known']) if p.get('known') else ''
    name = p['name'] + (' ?' if p.get('maybe') else '')
    w = max(len(name) * 20, len(p.get('role') or '') * 12.5, min(len(known), 34) * 11) + 52
    w = int(min(560, max(230, w)))
    lines = (1 if p.get('role') else 0) * 32 + (0 if not known else 28 if len(known) * 11 < w - 52 else 56)
    h = 40 + 40 + lines + (6 if known else 0) + (32 if p.get('unconfirmed') else 0)
    return (w + PHOTO[0], max(h, PHOTO[1])) if p.get('photo') else (w, h)


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def place(people):
    faces = [(f[0] * W, f[1] * H, f[2] * W, f[3] * H) for f in (p['face'] for p in people)]
    keep_off = [(x0 - 12, y0 - 12, x1 + 12, y1 + 12) for x0, y0, x1, y1 in faces]
    done, out = [], []
    for p, f in zip(people, faces):
        if not p['name']: continue
        w, h = size(p)
        cx, cy = (f[0] + f[2]) / 2, (f[1] + f[3]) / 2
        spots = [(f[2] + GAP, cy - h / 2), (f[0] - GAP - w, cy - h / 2), (cx - w / 2, f[3] + GAP), (cx - w / 2, f[1] - GAP - h),
                 (f[2] + GAP, f[3]), (f[0] - GAP - w, f[3]), (f[2] + GAP, f[1] - h), (f[0] - GAP - w, f[1] - h)]
        # A crowded picture: anywhere on a coarse grid, as near as possible.
        spots += [(x, y) for x in range(EDGE, W - w - EDGE, 90) for y in range(EDGE, H - h - EDGE, 60)]
        best = None
        for n, (x, y) in enumerate(spots):
            x, y = min(max(EDGE, x), W - EDGE - w), min(max(EDGE, y), H - EDGE - h)
            r = (x, y, x + w, y + h)
            cost = (sum(overlap(r, o) for o in done) * 20 + sum(overlap(r, o) for o in keep_off) * 10
                    + (abs(x + w / 2 - cx) + abs(y + h / 2 - cy)) + (0 if n < 2 else 150) + n * .01)      # beside the face if there is room
            if best is None or cost < best[0]: best = (cost, r)
        r = best[1]
        done.append((r[0] - 10, r[1] - 10, r[2] + 10, r[3] + 10))
        out.append({'name': p['name'], 'role': p.get('role') or '', 'known': p.get('known') or [], 'maybe': bool(p.get('maybe')), 'unconfirmed': bool(p.get('unconfirmed')), 'photo': p.get('photo') or '',
                    'x': round(r[0]), 'y': round(r[1]), 'w': w, 'h': h, 'face': [round(v) for v in f]})
    return out


def uncovered(people, cards):
    """The faces, as fractions, that no card lies over."""
    rects = [(c['x'], c['y'], c['x'] + c['w'], c['y'] + c['h']) for c in cards]
    return [p['face'] for p in people if not any(overlap((p['face'][0] * W, p['face'][1] * H, p['face'][2] * W, p['face'][3] * H), r) for r in rects)]
