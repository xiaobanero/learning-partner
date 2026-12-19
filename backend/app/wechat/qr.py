"""Offline QR Code (byte mode, ECC L) PNG rendering with Pillow."""

import io

from PIL import Image, ImageDraw

# version: (total_codewords, data_codewords, ec_codewords_per_block, block_count)
ECC_L_BLOCKS = {
    1: (26, 19, 7, 1),
    2: (44, 34, 10, 1),
    3: (70, 55, 15, 1),
    4: (100, 80, 20, 1),
    5: (134, 108, 26, 1),
    6: (172, 136, 18, 2),
    7: (196, 156, 20, 2),
    8: (242, 194, 24, 2),
    9: (292, 232, 30, 2),
    10: (346, 274, 36, 2),
}
ALIGNMENT = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}
REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}
ECC_L_FORMAT = 1  # L = 01
MASK = 0


class QRCodeError(ValueError):
    pass


def _gf_tables():
    exp = [0] * 512
    log = [0] * 256
    value = 1
    for index in range(255):
        exp[index] = value
        log[value] = index
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for index in range(255, 512):
        exp[index] = exp[index - 255]
    return exp, log


_GF_EXP, _GF_LOG = _gf_tables()


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree):
    poly = [1]
    for index in range(degree):
        root = _GF_EXP[index]
        nxt = [0] * (len(poly) + 1)
        for pos, coef in enumerate(poly):
            nxt[pos] ^= coef
            nxt[pos + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data, ec_count):
    gen = _rs_generator(ec_count)
    remainder = [0] * ec_count
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = remainder[1:] + [0]
        if factor:
            for index in range(ec_count):
                remainder[index] ^= _gf_mul(gen[index + 1], factor)
    return remainder


def _pick_version(byte_length):
    for version in sorted(ECC_L_BLOCKS):
        _total, data_codewords, _ec, _blocks = ECC_L_BLOCKS[version]
        count_bits = 8 if version < 10 else 16
        if 4 + count_bits + 8 * byte_length <= data_codewords * 8:
            return version
    raise QRCodeError("二维码内容过长")


def _data_codewords(payload, version):
    _total, data_codewords, ec, blocks = ECC_L_BLOCKS[version]
    count_bits = 8 if version < 10 else 16
    bits = []

    def put(value, length):
        for shift in range(length - 1, -1, -1):
            bits.append((value >> shift) & 1)

    put(0b0100, 4)
    put(len(payload), count_bits)
    for byte in payload:
        put(byte, 8)
    capacity = data_codewords * 8
    terminator = min(4, capacity - len(bits))
    put(0, terminator)
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for index in range(0, len(bits), 8):
        value = 0
        for bit in bits[index:index + 8]:
            value = (value << 1) | bit
        codewords.append(value)
    pads = [0xEC, 0x11]
    pad_index = 0
    while len(codewords) < data_codewords:
        codewords.append(pads[pad_index % 2])
        pad_index += 1
    block_size = data_codewords // blocks
    blocks_data = [
        codewords[start:start + block_size]
        for start in range(0, data_codewords, block_size)
    ]
    blocks_ec = [_rs_remainder(block, ec) for block in blocks_data]
    interleaved = []
    for index in range(block_size):
        for block in blocks_data:
            interleaved.append(block[index])
    for index in range(ec):
        for block in blocks_ec:
            interleaved.append(block[index])
    return interleaved


def _get_bit(value, index):
    return (value >> index) & 1


def _format_bits():
    data = (ECC_L_FORMAT << 3) | MASK
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version):
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (version << 12) | rem


def build_matrix(content):
    payload = str(content).encode("utf-8")
    if not payload:
        payload = b" "
    version = _pick_version(len(payload))
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    function = [[False] * size for _ in range(size)]

    def set_function(x, y, dark):
        if 0 <= x < size and 0 <= y < size:
            modules[y][x] = bool(dark)
            function[y][x] = True

    def draw_finder(cx, cy):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                distance = max(abs(dx), abs(dy))
                set_function(cx + dx, cy + dy, distance != 2 and distance != 4)

    draw_finder(3, 3)
    draw_finder(size - 4, 3)
    draw_finder(3, size - 4)
    for index in range(8, size - 8):
        set_function(6, index, index % 2 == 0)
        set_function(index, 6, index % 2 == 0)
    centers = ALIGNMENT[version]
    for row in centers:
        for col in centers:
            if (row == 6 and col == 6) or (row == 6 and col == size - 7) or (
                row == size - 7 and col == 6
            ):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_function(
                        col + dx, row + dy, max(abs(dx), abs(dy)) != 1
                    )
    # Format information (reserve before placing data).
    format_bits = _format_bits()
    for index in range(6):
        set_function(8, index, _get_bit(format_bits, index))
    set_function(8, 7, _get_bit(format_bits, 6))
    set_function(8, 8, _get_bit(format_bits, 7))
    set_function(7, 8, _get_bit(format_bits, 8))
    for index in range(9, 15):
        set_function(14 - index, 8, _get_bit(format_bits, index))
    for index in range(8):
        set_function(size - 1 - index, 8, _get_bit(format_bits, index))
    for index in range(8, 15):
        set_function(8, size - 15 + index, _get_bit(format_bits, index))
    set_function(8, size - 8, True)
    if version >= 7:
        bits = _version_bits(version)
        for index in range(18):
            bit = _get_bit(bits, index)
            a = size - 11 + index % 3
            b = index // 3
            set_function(a, b, bit)
            set_function(b, a, bit)

    codewords = _data_codewords(payload, version)
    bits = []
    for codeword in codewords:
        for shift in range(7, -1, -1):
            bits.append((codeword >> shift) & 1)
    bits.extend([0] * REMAINDER_BITS[version])

    index = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for offset in range(2):
                x = right - offset
                upward = ((right + 1) & 2) == 0
                y = (size - 1 - vert) if upward else vert
                if not function[y][x]:
                    bit = bits[index] if index < len(bits) else 0
                    if MASK == 0 and (y + x) % 2 == 0:
                        bit ^= 1
                    modules[y][x] = bool(bit)
                    index += 1
        right -= 2
    return modules


def render_png(content, scale=8, border=4):
    modules = build_matrix(content)
    size = len(modules)
    pixels = (size + border * 2) * scale
    image = Image.new("L", (pixels, pixels), 255)
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(modules):
        for col, dark in enumerate(line):
            if not dark:
                continue
            x0 = (col + border) * scale
            y0 = (row + border) * scale
            draw.rectangle(
                [x0, y0, x0 + scale - 1, y0 + scale - 1], fill=0
            )
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
