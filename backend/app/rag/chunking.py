from dataclasses import dataclass

SEPARATORS = ("\n## ", "\n### ", "\n\n", "\n", "。", " ")


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int | None
    section: str
    seq: int


def _pieces(text, size, separators):
    if len(text) <= size or not text:
        return [text] if text else []
    separator = next((item for item in separators if item and item in text), None)
    if separator is None:
        step = max(size, 1)
        return [text[index:index + step] for index in range(0, len(text), step)]
    parts = text.split(separator)
    if separator == "。":
        units = [f"{part}。" for part in parts[:-1] if part]
        if parts[-1]:
            units.append(parts[-1])
    else:
        units = [parts[0]] + [separator + part for part in parts[1:]]
    rest = separators[separators.index(separator) + 1:]
    atoms = []
    for unit in units:
        if not unit:
            continue
        atoms.extend(_pieces(unit, size, rest) if len(unit) > size else [unit])
    merged = []
    buffer = ""
    for atom in atoms:
        if buffer and len(buffer) + len(atom) <= size:
            buffer += atom
        else:
            if buffer:
                merged.append(buffer)
            buffer = atom
    if buffer:
        merged.append(buffer)
    return merged


def _overlap(parts, overlap):
    if overlap <= 0 or len(parts) < 2:
        return parts
    output = [parts[0]]
    for part in parts[1:]:
        prefix = output[-1][-overlap:]
        output.append(part if part.startswith(prefix) else prefix + part)
    return output


def chunk_blocks(blocks, title, size=1000, overlap=120):
    units = []
    for block in blocks:
        text = block.text.strip()
        if not text:
            continue
        section = block.section or title
        if block.kind in {"table", "code"}:
            units.append((block.text, block.page, section, True))
            continue
        for part in _pieces(text, size, SEPARATORS):
            if part.strip():
                units.append((part.strip(), block.page, section, False))
    packed = []
    for text, page, section, atomic in units:
        if (
            packed
            and not atomic
            and not packed[-1][3]
            and packed[-1][2] == section
            and len(packed[-1][0]) + 1 + len(text) <= size
        ):
            previous = packed[-1]
            packed[-1] = (f"{previous[0]}\n{text}", previous[1], section, False)
        else:
            packed.append((text, page, section, atomic))
    bodies = _overlap([item[0] for item in packed], overlap)
    chunks = []
    for index, body in enumerate(bodies):
        if not body.strip():
            continue
        _, page, section, _ = packed[index]
        label = section if section and section != title else title
        prefix = f"文档: {title} > {label}" if label != title else f"文档: {title}"
        if section and section != title:
            prefix = f"文档: {title} > {section}"
        chunks.append(Chunk(f"{prefix}\n{body}", page, section, len(chunks) + 1))
    return chunks
