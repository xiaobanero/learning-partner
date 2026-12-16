import re
from dataclasses import replace

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u2060"), None)


def _cjk(char):
    return bool(char) and "\u4e00" <= char <= "\u9fff"


def merge_lines(text):
    lines = text.split("\n")
    output = []
    buffer = ""
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if buffer:
                output.append(buffer)
                buffer = ""
            output.append("")
            continue
        if not buffer:
            buffer = stripped
            continue
        if buffer.endswith(("。", "！", "？", ".", "!", "?", "；", ";")):
            output.append(buffer)
            buffer = stripped
            continue
        joiner = "" if _cjk(buffer[-1]) or _cjk(stripped[0]) else " "
        buffer = f"{buffer}{joiner}{stripped}"
    if buffer:
        output.append(buffer)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(output)).strip()


def normalize(blocks):
    first = {}
    for block in blocks:
        if block.page and block.kind == "paragraph" and block.page not in first:
            first[block.page] = block.text.strip()
    repeated = {text for text in first.values() if text and sum(item == text for item in first.values()) >= 3}
    cleaned = []
    for block in blocks:
        text = merge_lines(block.text.translate(_ZERO_WIDTH))
        if not text or text in repeated:
            continue
        cleaned.append(replace(block, text=text))
    return cleaned


def clean_blocks(blocks, transform=None):
    try:
        return (transform or normalize)(blocks), None
    except (RuntimeError, ValueError, TypeError, re.error):
        return list(blocks), "清洗失败，已保留原始抽取"
