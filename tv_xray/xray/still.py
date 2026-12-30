"""Is the paused picture still on the screen? Compares the places where the faces were, so it needs no face model and works for drawn characters."""
import io
from PIL import Image

SIZE, SAME = 24, .85         # measured: 1.00 while paused, .4 to .6 for the same person a second or two later in the video


def patches(jpeg, faces):
    """faces: [x0, y0, x1, y1] as fractions. -> for each, a small grey patch as numbers with mean 0 and length 1; None if there is nothing in it to compare."""
    im = Image.open(io.BytesIO(jpeg)).convert('L')
    out = []
    for x0, y0, x1, y1 in faces:
        box = (x0 * im.width, y0 * im.height, x1 * im.width, y1 * im.height)
        v = list(im.resize((SIZE, SIZE), Image.Resampling.BOX, box=box).tobytes())
        mean = sum(v) / len(v)
        v = [x - mean for x in v]
        length = sum(x * x for x in v) ** .5
        out.append([x / length for x in v] if length > SIZE * 2 else None)       # 2 of 255 grey levels
    return out


def alike(a, b):
    """1: the same, whatever the brightness, so a player that dims its picture doesn't matter. About 0: unrelated."""
    return sum(x * y for x, y in zip(a, b)) if a and b else 0


class Still:
    def __init__(self, jpeg, faces):
        self.faces, self.before = faces, patches(jpeg, faces)

    def __call__(self, jpeg):
        """Half of the faces is enough: a notification or the player's controls may cover one."""
        pairs = [alike(a, b) for a, b in zip(self.before, patches(jpeg, self.faces)) if a]
        return not pairs or sum(s >= SAME for s in pairs) * 2 >= len(pairs)
