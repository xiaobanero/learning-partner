import math
from itertools import groupby, pairwise


def normalize_score(value, semantics):
    if type(value) not in (float, int) or not math.isfinite(value):
        return None
    if semantics == 'probability':
        return float(value) if 0 <= value <= 1 else None
    if semantics == 'logits':
        return 1 / (1 + math.exp(-max(-700, min(700, value))))
    return None


def fit_mapping(samples):
    blocks = []
    for x, group in groupby(sorted(samples), key=lambda row: row[0]):
        values = [y for _,y in group]
        blocks.append([x, x, float(sum(values)), len(values)])
        while len(blocks) > 1 and blocks[-2][2] / blocks[-2][3] > blocks[-1][2] / blocks[-1][3]:
            b = blocks.pop()
            a = blocks.pop()
            blocks.append([a[0], b[1], a[2] + b[2], a[3] + b[3]])
    return [[(a+b)/2, total/n] for a, b, total, n in blocks]


def calibrated_score(raw, config, fingerprint):
    if not config or not config.get('validated') or config.get('fingerprint') != list(fingerprint):
        return None
    if type(raw) not in (int, float) or not math.isfinite(raw):
        return None
    points = config.get('mapping', [])
    if not points:
        return None
    if raw <= points[0][0]:
        return points[0][1]
    for (x, y), (xx, yy) in pairwise(points):
        if raw <= xx:
            return y + (yy-y)*(raw-x)/(xx-x) if xx != x else yy
    return points[-1][1]
