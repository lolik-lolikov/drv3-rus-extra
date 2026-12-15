"""Проверить два ручных архива v2.4 по исходному pkg/payload без установки игры."""
import argparse
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FONT = "data/win/game_resident/game_resident_us.spc"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def inspect_zip(folder, variant):
    path = folder / f"DRV3_Rus_Extra_{variant}_v2.4.zip"
    guide = f"УСТАНОВКА_{variant}.txt"
    hashes = {}
    with zipfile.ZipFile(path) as z:
        check(z.namelist().count(guide) == 1, guide)
        expected = (ROOT / "docs" / guide).read_text(encoding="utf-8-sig")
        check(z.read(guide).decode("utf-8-sig").replace("\r\n", "\n") == expected, guide)
        for name in z.namelist():
            if name == guide:
                continue
            key = name.casefold()
            check(name.startswith("data/win/") and key.endswith(".spc"), name)
            check(key not in hashes and "\\" not in name and ":" not in name, name)
            check(all(p not in ("", ".", "..") for p in name.split("/")), name)
            data = z.read(name)
            check(data.startswith(b"CPS."), name)
            hashes[key] = (hashlib.sha1(data).digest(), hashlib.sha256(data).digest())
    return hashes


def verify(folder, payload):
    clean = inspect_zip(folder, "Clean")
    main = inspect_zip(folder, "MainRU")
    check(len(clean) == 324 and len(main) == 323, "Неполный комплект")
    check(clean.keys() - main.keys() == {FONT}, "Неверный комплект шрифтов")
    check(all(clean.get(k) == v for k, v in main.items()), "Различаются общие SPC")
    pending = set(clean)
    for row in (payload / "manifest.txt").read_text(encoding="utf-8-sig").splitlines():
        if not row.strip():
            continue
        kind, file, target = row.split("\t")
        if target.startswith("BYNAME:"):
            matches = [p for p in clean if p.endswith("/" + target[7:].casefold())]
            check(len(matches) == 1, target)
            key = matches[0]
        else:
            key = target.casefold()
        check(key in pending and (kind == "PATCHA") == (key == FONT), target)
        pending.remove(key)
        source = (payload / file).read_bytes()
        if kind == "FULL":
            check(clean[key][1] == hashlib.sha256(source).digest(), target)
        else:
            check(kind in ("PATCH", "PATCHA") and source.startswith(b"DRVP"), file)
            check(clean[key][0] == source[44:64], target)
    check(not pending, sorted(pending))
    print("Clean: 324, MainRU: 323. Все файлы совпали с манифестом v2.4.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--payload", type=Path, default=ROOT / "pkg/payload")
    args = parser.parse_args()
    verify(args.out, args.payload)
