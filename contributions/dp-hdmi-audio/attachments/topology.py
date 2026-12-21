"""Reference script: link DP widgets and routes into TB710FU's stock AudioReach topology."""
import hashlib
import pathlib
import struct


def parse(path, checksum):
    b = pathlib.Path(path).read_bytes()
    assert hashlib.sha256(b).hexdigest() == checksum
    result = {}
    while b:
        m, abi, v, t, h, vt, size, i, n = struct.unpack_from("<9I", b)
        assert m == 0x41536F43 and h == 36 and len(b) >= h + size and (t, i) not in result
        result[t, i] = (b[:h], b[h : h + size])
        b = b[h + size :]
    return result


def main():
    base = parse(
        "/lib/firmware/qcom/sm8650/Lenovo-TB710FU-tplg.bin",
        "6e11eece0902ddb87ba6f02aa3e6b84d449a96b71fd4cf68631baceffcb48dd3",
    )
    dp = parse(
        "donor.bin",
        "09ccab906943a45cf90af44e32d7432ff2b64c5bc2b63895222fbd19f1315df4",
    )

    def append(key, extra, num):
        head, data = base[key]
        head = bytearray(head)
        struct.pack_into("<I", head, 24, len(data) + len(extra))
        struct.pack_into("<I", head, 32, struct.unpack_from("<I", head, 32)[0] + num)
        base[key] = (head, data + extra)

    assert dp[5, 0][1] == b"".join(base[5, i][1] for i in (0, 1, 2, 40, 113))
    assert dp[4, 1][1].startswith(base[4, 1][1])
    assert dp[7, 0][1] == b"".join(base[7, i][1] for i in (0, 1, 2))
    assert b"device104.display_port_rx1" in dp[5, 1][1]
    append((5, 1), dp[5, 1][1], 2)
    append((4, 1), dp[4, 1][1][-396:], 3)
    base[5, 104] = dp[5, 104]
    base[4, 104] = dp[4, 104]
    base[8, 0] = dp[8, 0]
    keys = [(8, 0)] + [
        (t, i) for t in (5, 7, 4) for i in sorted(k[1] for k in base if k[0] == t)
    ]
    pathlib.Path("Lenovo-TB710FU-tplg.bin").write_bytes(
        b"".join(bytes(base[k][0]) + base[k][1] for k in keys)
    )


if __name__ == "__main__":
    main()
