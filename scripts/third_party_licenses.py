"""
배포본에 함께 들어가는 오픈소스의 라이선스를 한 파일로 모은다.

exe와 zip에는 다른 사람이 만든 프로그램이 들어가고, 그 라이선스 대부분이 저작권 표시와
전문을 함께 전달하도록 요구한다. 목록을 손으로 적어 두면 패키지가 바뀔 때 어긋나므로,
rookery.spec과 build_zip.py가 빌드할 때마다 실제로 넣은 것에서 뽑아 만든다.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from importlib.metadata import Distribution
from pathlib import Path

#: 앱 화면(설정 → 정보)이 여는 주소와 맞춘 위치. backend/app/static 기준이다.
STATIC_PATH = "assets/third-party-licenses.txt"

_LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|notice)([-._].*)?$", re.IGNORECASE)
_NOT_A_TEXT = {".py", ".pyc", ".pyi", ".js", ".json"}

#: 전문을 빠뜨리고 배포되는 npm 패키지에 쓰는 MIT 표준 문구.
_MIT = """MIT License

Copyright (c) {author}

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."""


@dataclass(frozen=True)
class Component:
    name: str
    version: str
    license: str
    url: str
    texts: tuple[str, ...]


def _is_license(path: Path) -> bool:
    return bool(_LICENSE_FILE.match(path.name)) and path.suffix.lower() not in _NOT_A_TEXT


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip()


def python_components(distributions: Iterable[Distribution]) -> list[Component]:
    """설치된 파이썬 패키지에서 라이선스를 읽는다."""
    components = []
    for dist in distributions:
        meta = dist.metadata
        classifiers = [
            line.rsplit(" :: ", 1)[-1]
            for line in meta.get_all("Classifier", [])
            if line.startswith("License ::")
        ]
        # License 칸에 전문을 통째로 넣는 패키지가 있어 첫 줄만 쓴다.
        written = (meta.get("License") or "").strip().split("\n")[0]
        name = meta.get("License-Expression") or ", ".join(classifiers) or written or "표시 없음"
        files = [Path(str(dist.locate_file(file))) for file in dist.files or []]
        components.append(
            Component(
                name=meta["Name"],
                version=dist.version,
                license=name,
                url=f"https://pypi.org/project/{meta['Name']}/{dist.version}/",
                texts=tuple(_read(file) for file in files if _is_license(file) and file.is_file()),
            )
        )
    return components


def _author(package: dict) -> str:
    """package.json에서 저작자를 찾는다. 적지 않은 패키지는 저장소 주인으로 대신한다."""
    author = package.get("author") or ""
    if isinstance(author, dict):
        author = author.get("name", "")
    repository = package.get("repository") or ""
    if isinstance(repository, dict):
        repository = repository.get("url", "")
    owner = re.search(r"github\.com[/:]([^/]+)/", repository)
    return author or (owner.group(1) if owner else package["name"])


def web_components(frontend: Path) -> list[Component]:
    """화면에 묶여 들어가는 npm 패키지에서 라이선스를 읽는다."""
    lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
    components = []
    for location, info in lock["packages"].items():
        # tailwindcss는 개발용 패키지지만 기본 스타일이 결과 CSS에 그대로 들어간다.
        build_only = info.get("dev") or info.get("devOptional") or info.get("optional")
        if not location or (build_only and location != "node_modules/tailwindcss"):
            continue
        name = location.rsplit("node_modules/", 1)[-1]
        folder = frontend / location
        texts = tuple(_read(file) for file in sorted(folder.iterdir()) if _is_license(file) and file.is_file())
        if not texts and info.get("license") == "MIT":
            package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
            texts = (_MIT.format(author=_author(package)),)
        components.append(
            Component(
                name=name,
                version=info["version"],
                license=info.get("license", "표시 없음"),
                url=f"https://www.npmjs.com/package/{name}/v/{info['version']}",
                texts=texts,
            )
        )
    return components


def python_itself(license_file: Path, version: str) -> Component:
    return Component(
        name="Python",
        version=version,
        license="PSF-2.0",
        url="https://www.python.org/",
        texts=(_read(license_file),),
    )


def render(components: Iterable[Component]) -> str:
    """목록과 전문을 사람이 읽을 수 있는 글로 만든다. 같은 전문은 한 번만 싣는다."""
    unique = sorted(set(components), key=lambda item: (item.name.lower(), item.version))
    lines = [
        "Rookery에 함께 들어 있는 오픈소스",
        "=" * 60,
        "",
        "Rookery는 MIT 라이선스입니다. 소스와 빌드 방법: https://github.com/eruminyu/Rookery",
        "아래 구성 요소는 고치지 않은 원본이며, 각자의 라이선스를 따릅니다.",
        "소스는 이름 옆 주소에서 받을 수 있습니다.",
        "",
    ]
    for item in unique:
        if item.name.lower() == "pystray":
            # LGPL은 이 라이브러리를 쓴다는 사실과 바꿔 끼울 방법을 눈에 띄게 알리도록 요구한다.
            lines += [
                f"트레이 아이콘은 pystray {item.version}을 사용합니다. Copyright (C) 2016-2022 Moses Palmér.",
                "pystray는 GNU LGPL 3.0으로 배포되며 전문은 아래에 있습니다.",
                "zip 배포본에서는 app\\lib\\pystray 폴더를 고친 버전으로 바꾸면 되고,",
                "exe는 고친 pystray를 설치한 뒤 위 저장소의 방법대로 다시 빌드하면 됩니다.",
                "",
            ]
    lines += ["목록", "-" * 60]
    lines += [f"{item.name} {item.version} | {item.license} | {item.url}" for item in unique]
    lines += ["", "전문", "-" * 60]

    owners: dict[str, list[str]] = {}
    texts: dict[str, str] = {}
    for item in unique:
        for text in item.texts:
            key = " ".join(text.split())
            texts.setdefault(key, text)
            owner = f"{item.name} {item.version}"
            if owner not in owners.setdefault(key, []):
                owners[key].append(owner)
    for key, names in owners.items():
        lines += ["", "=" * 60, ", ".join(names), "=" * 60, "", texts[key]]
    return "\n".join(lines) + "\n"


def write(components: Iterable[Component], target: Path) -> None:
    components = list(components)
    for item in components:
        if not item.texts:
            print(f"[라이선스] 전문이 없어 이름만 적습니다: {item.name} {item.version} ({item.license})", file=sys.stderr)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(components), encoding="utf-8", newline="\r\n")
    print(f"[라이선스] {len(set(components))}개를 적었습니다: {target}")
