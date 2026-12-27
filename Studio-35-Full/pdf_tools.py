"""Reorder or merge selected pages inside a bounded worker."""

import io, json, sys, subprocess, re, os
from pathlib import Path
from pages import LIMIT


def indices(spec, n):
    if not spec:
        return list(range(n))
    if not isinstance(spec, str) or len(spec) > 500:
        raise ValueError()
    result = []
    for token in spec.replace(" ", "").split(","):
        if not re.fullmatch(r"[1-9][0-9]{0,3}(-[1-9][0-9]{0,3})?", token):
            raise ValueError()
        a, *b = map(int, token.split("-"))
        end = b[0] if b else a
        if not 1 <= a <= end <= n:
            raise ValueError()
        result.extend(range(a - 1, end))
        if len(result) > 1000:
            raise ValueError()
    if len(set(result)) != len(result):
        raise ValueError()
    return result


def assemble(items):
    data = (
        json.dumps([(len(raw), s) for raw, s in items]).encode()
        + b"\n"
        + b"".join(raw for raw, _ in items)
    )
    try:
        r = subprocess.run(
            [sys.executable, str(Path(__file__).resolve())],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=32,
            check=True,
            env={
                k: v
                for k, v in os.environ.items()
                if k in ("PATH", "SYSTEMROOT", "WINDIR", "PYTHONPATH", "TMP", "TEMP")
            },
        )
        num, raw = r.stdout.split(b"\n", 1)
        if not 0 < len(raw) <= LIMIT:
            raise ValueError()
        return int(num), raw
    except Exception:
        raise ValueError(
            "Проверьте номера страниц и размер документов. Итоговый файл должен быть до 15 МБ."
        ) from None


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (20, 25))
        resource.setrlimit(resource.RLIMIT_AS, (700 * 1024**2, 700 * 1024**2))
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter()
    for size, spec in json.loads(sys.stdin.buffer.readline(100000)):
        r = PdfReader(io.BytesIO(sys.stdin.buffer.read(size)))
        if r.is_encrypted:
            raise ValueError()
        for i in indices(spec, len(r.pages)):
            if len(w.pages) >= 1000:
                raise ValueError()
            w.add_page(r.pages[i], excluded_keys=["/AA", "/Annots"])
    if not len(w.pages):
        raise ValueError()
    out = io.BytesIO()
    w.write(out)
    if out.tell() > LIMIT:
        raise ValueError()
    sys.stdout.buffer.write(str(len(w.pages)).encode() + b"\n" + out.getvalue())
