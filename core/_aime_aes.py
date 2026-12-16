"""Minimal FIPS-197 AES-128 ECB codec for the legacy AimeDB wire format.

This table-based implementation is not constant-time. It is only used with the
public, fixed protocol key; it is not a general-purpose encryption API.
"""


def _xtime(value):
    return ((value << 1) ^ (0x11B if value & 0x80 else 0)) & 0xFF


def _mul(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = _xtime(a)
        b >>= 1
    return result


def _sbox_entry(value):
    # Multiplicative inverse in GF(2^8), then the AES affine transform.
    inv = value
    for _ in range(6):
        inv = _mul(_mul(inv, inv), value)
    inv = _mul(inv, inv)  # value**254 (maps zero to zero)
    return 0x63 ^ inv ^ ((inv << 1 | inv >> 7) & 255) ^ ((inv << 2 | inv >> 6) & 255) ^ (
        (inv << 3 | inv >> 5) & 255) ^ ((inv << 4 | inv >> 4) & 255)


_SBOX = tuple(map(_sbox_entry, range(256)))
_INV_SBOX = tuple(sorted(range(256), key=_SBOX.__getitem__))


def _shift_rows(state, direction):
    # AES state is stored in column-major order.
    return [state[4 * ((col + direction * row) % 4) + row] for col in range(4) for row in range(4)]


def _mix_columns(state, inverse=False):
    for i in range(0, 16, 4):
        a, b, c, d = state[i:i + 4]
        if inverse:
            u, v = _xtime(_xtime(a ^ c)), _xtime(_xtime(b ^ d))
            a, b, c, d = a ^ u, b ^ v, c ^ u, d ^ v
        total = a ^ b ^ c ^ d
        state[i:i + 4] = (a ^ total ^ _xtime(a ^ b), b ^ total ^ _xtime(b ^ c),
                          c ^ total ^ _xtime(c ^ d), d ^ total ^ _xtime(d ^ a))


def _add_key(state, key):
    return [a ^ b for a, b in zip(state, key)]


class AES128ECB:
    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("AES-128 requires a 16-byte key")
        self._keys = [list(key)]
        rcon = 1
        for _ in range(10):
            prev = self._keys[-1]
            tail = [_SBOX[prev[i]] for i in (13, 14, 15, 12)]
            tail[0] ^= rcon
            expanded = _add_key(prev[:4], tail)
            for i in range(4, 16):
                expanded.append(prev[i] ^ expanded[i - 4])
            self._keys.append(expanded)
            rcon = _xtime(rcon)

    def _encrypt_block(self, block):
        state = _add_key(block, self._keys[0])
        for n in range(1, 11):
            state = _shift_rows([_SBOX[b] for b in state], 1)
            if n != 10:
                _mix_columns(state)
            state = _add_key(state, self._keys[n])
        return bytes(state)

    def _decrypt_block(self, block):
        state = _add_key(block, self._keys[10])
        for n in range(9, -1, -1):
            state = _add_key([_INV_SBOX[b] for b in _shift_rows(state, -1)], self._keys[n])
            if n:
                _mix_columns(state, inverse=True)
        return bytes(state)

    @staticmethod
    def _apply(data, transform):
        if len(data) % 16:
            raise ValueError("AES ECB input must be block-aligned")
        return b"".join(transform(data[i:i + 16]) for i in range(0, len(data), 16))

    def encrypt(self, data: bytes) -> bytes:
        return self._apply(data, self._encrypt_block)

    def decrypt(self, data: bytes) -> bytes:
        return self._apply(data, self._decrypt_block)
