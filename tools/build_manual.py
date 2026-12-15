"""Собрать ZIP Clean и MainRU v2.4 из payload и двух оригинальных CPK. Python 3.9+."""
import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
from pathlib import Path
import struct
import tempfile
import zipfile

from cpk import open_cpk
from mkdelta import apply

ROOT = Path(__file__).resolve().parents[1]
ARCHIVES = ("partition_data_win_us.cpk", "partition_resident_win.cpk")
FONT = "game_resident/game_resident_US.spc"
VARIANTS = ("Clean", "MainRU")


def index_files(win, stack):
    index = {}
    for name in ARCHIVES:
        cpk = open_cpk(win / name)
        src = stack.enter_context(cpk["f"])
        header = cpk["H"]
        base = min(header["TocOffset"], header["ContentOffset"] or header["TocOffset"])
        for row in cpk["toc"].rows:
            path = "/".join(filter(None, (row["DirName"], row["FileName"])))
            if (path.casefold() in index or ":" in path or "\\" in path
                    or any(p in ("", ".", "..") for p in path.split("/"))):
                raise ValueError(f"Недопустимый или повторный путь в CPK: {path}")
            if row["ExtractSize"] != row["FileSize"]:
                raise ValueError(f"Не поддерживается сжатый файл: {path}")
            index[path.casefold()] = (path, src, base + row["FileOffset"], row["FileSize"])
    return index


def resolve(target, index):
    if target.startswith("BYNAME:"):
        suffix = "/" + target[7:].casefold()
        names = [name for name in index if ("/" + name).endswith(suffix)]
    else:
        names = [target.removeprefix("data/win/").casefold()]
    if len(names) != 1 or names[0] not in index or not names[0].endswith(".spc"):
        raise ValueError(f"Нет однозначного соответствия в CPK: {target}")
    return index[names[0]]


def patched(original, patch, path):
    magic, version, old_size, old_hash, new_size, new_hash = struct.unpack_from("<4sIQ20sQ20s", patch)
    if (magic, version) != (b"DRVP", 1):
        raise ValueError(f"Неизвестный формат патча для {path}")
    if len(original) != old_size or hashlib.sha1(original).digest() != old_hash:
        raise ValueError(f"Другая версия оригинала: {path}")
    data = apply(original, patch)
    if len(data) != new_size or hashlib.sha1(data).digest() != new_hash:
        raise ValueError(f"Некорректный результат патча: {path}")
    return data


def write_entry(z, name, data):
    # Одинаковые входные данные дают одинаковый ZIP в одной версии zlib.
    entry = zipfile.ZipInfo(name, (2026, 10, 16, 0, 0, 0))
    entry.create_system = 0
    entry.external_attr = 0x20
    z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def translations(win, payload):
    rows = (payload / "manifest.txt").read_text(encoding="utf-8-sig").splitlines()
    entries = [line.split("\t") for line in rows if line.strip()]
    if Counter(row[0] for row in entries) != {"FULL": 7, "PATCH": 316, "PATCHA": 1}:
        raise ValueError("Нужен полный манифест v2.4")
    with ExitStack() as stack:
        index = index_files(win, stack)
        for kind, file, target in entries:
            path, src, offset, size = resolve(target, index)
            if (kind == "PATCHA") != (path.casefold() == FONT.casefold()):
                raise ValueError(f"Ошибка разделения шрифтов: {path}")
            data = (payload / file).read_bytes()
            if kind != "FULL":
                src.seek(offset)
                data = patched(src.read(size), data, path)
            yield path, data


def package(files, out):
    """Общие ресурсы попадают в оба ZIP. Основной шрифт нужен только чистой игре."""
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        archives = {v: Path(tmp) / f"DRV3_Rus_Extra_{v}_v2.4.zip" for v in VARIANTS}
        with ExitStack() as stack:
            zips = {}
            for variant, archive in archives.items():
                zips[variant] = stack.enter_context(zipfile.ZipFile(archive, "w"))
                guide = ROOT / "docs" / f"УСТАНОВКА_{variant}.txt"
                text = guide.read_text(encoding="utf-8-sig").replace("\n", "\r\n")
                write_entry(zips[variant], guide.name, text.encode("utf-8-sig"))
            seen = set()
            for path, data in files:
                key = path.casefold()
                if (key in seen or not key.endswith(".spc") or data[:4] != b"CPS."
                        or ":" in path or "\\" in path
                        or any(p in ("", ".", "..") for p in path.split("/"))):
                    raise ValueError(f"Недопустимый или повторный ресурс: {path}")
                seen.add(key)
                write_entry(zips["Clean"], f"data/win/{path}", data)
                if key != FONT.casefold():
                    write_entry(zips["MainRU"], f"data/win/{path}", data)
            if len(seen) != 324 or FONT.casefold() not in seen:
                raise ValueError("Нужны 323 файла перевода и шрифт для чистой игры")
        for archive in archives.values():
            with zipfile.ZipFile(archive) as z:
                error = z.testzip()
                if error:
                    raise ValueError(f"Ошибка CRC: {error}")
        return [archive.replace(out / archive.name) for archive in archives.values()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("win", type=Path, help="Папка с двумя CPK, например data/win")
    parser.add_argument("--payload", type=Path, default=ROOT / "pkg/payload")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    results = package(translations(args.win, args.payload), args.out)
    for result in results:
        print(result, result.stat().st_size, hashlib.sha256(result.read_bytes()).hexdigest())
