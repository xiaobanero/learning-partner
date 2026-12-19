"""Sentence based WeChat message segmentation."""

SENTENCE_ENDS = "。！？!?"
LONG_NOTICE = "（内容较长，请在网页端查看完整回答）"
FINISH = "（完）"
DEFAULT_LIMIT = 120
DEFAULT_MAX_CHUNKS = 8


def split_text(text, limit=DEFAULT_LIMIT, max_chunks=None, newlines=True):
    """Split text on sentence ends/newlines or at limit characters."""
    value = str(text or "")
    limit = max(1, int(limit or DEFAULT_LIMIT))
    chunks = []
    buffer = ""
    for char in value:
        buffer += char
        boundary = char in SENTENCE_ENDS or (newlines and char == "\n")
        if boundary or len(buffer) >= limit:
            chunk = buffer.strip()
            if chunk:
                chunks.append(chunk)
            buffer = ""
            if max_chunks is not None and len(chunks) >= max_chunks:
                break
    tail = buffer.strip()
    if tail and (max_chunks is None or len(chunks) < max_chunks):
        chunks.append(tail)
    return chunks


def _append_suffix(chunk, suffix):
    if not chunk:
        return suffix
    return chunk + "\n" + suffix


def split_delivery(text, limit=DEFAULT_LIMIT, max_chunks=DEFAULT_MAX_CHUNKS,
                   finishing=True, notice=LONG_NOTICE, newlines=True):
    """Split a static reply; overflow keeps at most max_chunks and ends with notice."""
    max_chunks = max(1, int(max_chunks or DEFAULT_MAX_CHUNKS))
    chunks = split_text(text, limit=limit, newlines=newlines)
    if not chunks:
        return [FINISH] if finishing else []
    if len(chunks) <= max_chunks:
        if finishing:
            chunks[-1] = _append_suffix(chunks[-1], FINISH)
        return chunks
    kept = chunks[:max_chunks - 1]
    remainder = chunks[max_chunks - 1]
    kept.append(_append_suffix(remainder[:limit], notice))
    return kept


def split_numbered(text, limit=DEFAULT_LIMIT, max_chunks=DEFAULT_MAX_CHUNKS,
                   notice=LONG_NOTICE):
    """Split a Markdown export and prefix every chunk with (i/N)."""
    max_chunks = max(1, int(max_chunks or DEFAULT_MAX_CHUNKS))
    chunks = split_text(text, limit=limit, newlines=False)
    if not chunks:
        return []
    if len(chunks) > max_chunks:
        kept = chunks[:max_chunks - 1]
        kept.append(_append_suffix(chunks[max_chunks - 1][:limit], notice))
        chunks = kept
    total = len(chunks)
    return [f"({index}/{total}) {chunk}" for index, chunk in enumerate(chunks, 1)]


class StreamSegmenter:
    """Incrementally flush sentence chunks while streaming a model answer.

    Chunks before the final slot are emitted eagerly so the first reply can be
    sent as soon as the first sentence is complete. The last allowed slot is
    held until finish() so it can carry "（完）" or the overflow notice.
    """

    def __init__(self, limit=DEFAULT_LIMIT, max_chunks=DEFAULT_MAX_CHUNKS,
                 finishing=True, notice=LONG_NOTICE):
        self.limit = max(1, int(limit or DEFAULT_LIMIT))
        self.max_chunks = max(1, int(max_chunks or DEFAULT_MAX_CHUNKS))
        self.finishing = finishing
        self.notice = notice
        self.buffer = ""
        self.emitted = 0
        self.overflow = False

    def _take(self):
        if self.emitted >= self.max_chunks - 1:
            return None
        buffer = self.buffer
        cut = None
        for index, char in enumerate(buffer):
            if char in SENTENCE_ENDS or char == "\n":
                cut = index + 1
                break
            if index + 1 >= self.limit:
                cut = index + 1
                break
        if cut is None:
            return None
        chunk = buffer[:cut].strip()
        self.buffer = buffer[cut:]
        if chunk:
            self.emitted += 1
            return chunk
        return None

    def feed(self, text):
        self.buffer += str(text or "")
        chunks = []
        while True:
            chunk = self._take()
            if chunk is None:
                break
            chunks.append(chunk)
        if self.emitted >= self.max_chunks - 1 and len(self.buffer) > self.limit:
            # Overflow beyond the final allowed slot: remember it, but only keep
            # enough for the diagnostic final chunk.
            self.buffer = self.buffer[: self.limit]
            self.overflow = True
        return chunks

    def finish(self):
        chunks = []
        # Flush any remaining output produced while still under the guard.
        while self.emitted < self.max_chunks - 1:
            chunk = self._take()
            if chunk is None:
                break
            chunks.append(chunk)
        tail = self.buffer.strip()
        self.buffer = ""
        if self.overflow:
            chunks.append(_append_suffix(tail[: self.limit], self.notice))
            return chunks
        if tail:
            if self.finishing:
                chunks.append(_append_suffix(tail, FINISH))
            else:
                chunks.append(tail)
        elif self.finishing:
            chunks.append(FINISH)
        return chunks
