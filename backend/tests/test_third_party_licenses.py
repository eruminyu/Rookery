"""배포본에 넣는 라이선스 파일이 실제로 들어간 구성 요소를 빠짐없이 담는지 검증한다."""

import importlib.util
import json
import sys
from importlib.metadata import PathDistribution
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "third_party_licenses.py"


@pytest.fixture(scope="module")
def licenses():
    spec = importlib.util.spec_from_file_location("third_party_licenses", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # dataclass가 자기 모듈을 sys.modules에서 찾는다.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules[spec.name]


def _install(site: Path, name: str, version: str, extra: str, files: dict[str, str]) -> PathDistribution:
    info = site / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n{extra}", encoding="utf-8")
    for path, text in files.items():
        (info / path).parent.mkdir(parents=True, exist_ok=True)
        (info / path).write_text(text, encoding="utf-8")
    record = "".join(f"{info.name}/{path},,\n" for path in files)
    (info / "RECORD").write_text(record, encoding="utf-8")
    return PathDistribution(info)


def test_python_packages_keep_their_license_texts(licenses, tmp_path):
    first = _install(tmp_path, "alpha", "1.0", "License-Expression: MIT\n", {"licenses/LICENSE": "공통 전문"})
    second = _install(
        tmp_path, "beta", "2.0", "Classifier: License :: OSI Approved :: BSD License\n",
        {"COPYING.txt": "공통   전문", "license.py": "print('코드')"},
    )

    text = licenses.render(licenses.python_components([first, second]))

    assert "alpha 1.0 | MIT | https://pypi.org/project/alpha/1.0/" in text
    assert "beta 2.0 | BSD License |" in text
    assert "alpha 1.0, beta 2.0" in text, "같은 전문은 한 번만 싣고 주인을 모두 적는다"
    assert text.count("공통") == 1
    assert "print(" not in text


def test_lgpl_component_is_announced_before_the_list(licenses, tmp_path):
    """LGPL은 그 라이브러리를 쓴다는 사실을 눈에 띄게 알리도록 요구한다."""
    pystray = _install(tmp_path, "pystray", "0.19.5", "License: LGPLv3\n", {"COPYING.LGPL": "LGPL 전문"})

    text = licenses.render(licenses.python_components([pystray]))

    assert text.index("Moses Palmér") < text.index("목록")
    assert "LGPL 전문" in text


def test_web_packages_skip_build_tools(licenses, tmp_path):
    packages = {
        "": {"version": "1.0.0"},
        "node_modules/react": {"version": "19.0.0", "license": "MIT"},
        "node_modules/no-text": {"version": "1.2.3", "license": "MIT"},
        "node_modules/vite": {"version": "6.0.0", "license": "MIT", "dev": True},
        "node_modules/tailwindcss": {"version": "4.0.0", "license": "MIT", "dev": True},
    }
    (tmp_path / "package-lock.json").write_text(json.dumps({"packages": packages}), encoding="utf-8")
    for name in ("react", "vite", "tailwindcss"):
        (tmp_path / "node_modules" / name).mkdir(parents=True)
        (tmp_path / "node_modules" / name / "LICENSE").write_text(f"{name} 전문", encoding="utf-8")
    (tmp_path / "node_modules" / "no-text").mkdir()
    (tmp_path / "node_modules" / "no-text" / "package.json").write_text(
        json.dumps({"name": "no-text", "repository": {"url": "git+https://github.com/someone/no-text.git"}}), encoding="utf-8"
    )

    found = {item.name: item for item in licenses.web_components(tmp_path)}

    assert set(found) == {"react", "no-text", "tailwindcss"}, "기본 스타일이 결과물에 들어가는 tailwindcss는 남긴다"
    assert "Copyright (c) someone" in found["no-text"].texts[0]
