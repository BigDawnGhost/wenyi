"""Offline contracts for Git identities and downloadable component assets."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

pytestmark = pytest.mark.packaging

ROOT = Path(__file__).resolve().parents[3]


def script(name):
    path = next((ROOT / "scripts").rglob(f"{name}.py"))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def versions():
    return script("release_version")


@pytest.mark.parametrize(
    ("python", "semver"),
    [
        ("1.2", "1.2.0"),
        ("1.2.3", "1.2.3"),
        ("1.2.3a1", "1.2.3-alpha.1"),
        ("1.2.3b2", "1.2.3-beta.2"),
        ("1.2.3rc4", "1.2.3-rc.4"),
        ("1.2.4.dev3+gabc123", "1.2.4-dev.3+gabc123"),
        ("1.2.3rc2.dev1+gabc", "1.2.3-rc.2.dev.1+gabc"),
        ("1.2.3+d20261001", "1.2.3-dev.0+d20261001"),
        ("255.255.65535", "255.255.65535"),
    ],
)
def test_version_normalization(versions, python, semver):
    assert versions.normalize(python)["version"] == semver


@pytest.mark.parametrize(
    "value", ["1!1.2.3", "1.2.3.post1", "1.2.3.4", "256.1.1", "1.256.1", "1.1.65536"]
)
def test_unsupported_installer_versions_fail(versions, value):
    with pytest.raises(ValueError):
        versions.normalize(value)


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


@pytest.fixture
def repository(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Packaging Test")
    git(tmp_path, "config", "user.email", "packaging@example.invalid")
    (tmp_path / "source").write_text("initial")
    git(tmp_path, "add", "source")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-m", "initial")
    git(tmp_path, "tag", "v1.2.3")
    return tmp_path


def test_tag_checkout_and_dirty_contract(versions, repository):
    assert versions.resolve(repository, "v1.2.3")["version"] == "1.2.3"
    # SCM ignores unrelated untracked documentation.
    (repository / "notes").write_text("not product source")
    assert versions.resolve(repository, "v1.2.3")["version"] == "1.2.3"
    (repository / "source").write_text("modified")
    with pytest.raises(ValueError, match="clean"):
        versions.resolve(repository, "v1.2.3")
    assert "-dev." in versions.resolve(repository)["version"]
    git(repository, "add", "source")
    git(repository, "-c", "core.hooksPath=/dev/null", "commit", "-m", "next")
    assert "-dev." in versions.resolve(repository)["version"]
    with pytest.raises(ValueError, match="checkout"):
        versions.resolve(repository, "v1.2.3")
    with pytest.raises(subprocess.CalledProcessError):
        versions.resolve(repository, "v9.9.9")


def test_version_override_rejected(versions, repository, monkeypatch):
    monkeypatch.setenv("SETUPTOOLS_SCM_PRETEND_VERSION", "9.9.9")
    with pytest.raises(ValueError, match="override"):
        versions.resolve(repository)


def test_explicit_tag_must_match_python_metadata(versions, repository, monkeypatch):
    monkeypatch.setattr(versions, "get_version", lambda **_: "1.2.4")
    with pytest.raises(ValueError, match="disagree"):
        versions.resolve(repository, "v1.2.3")


@pytest.mark.parametrize("tag", ["v1.2.4rc1", "v1.2.4.dev1", "v1.2.4+local"])
def test_release_tag_prerelease_policy(versions, repository, tag):
    git(repository, "tag", tag)
    git(repository, "tag", "-d", "v1.2.3")
    if "rc" in tag:
        assert versions.resolve(repository, tag)["version"] == "1.2.4-rc.1"
    else:
        with pytest.raises(ValueError, match="development/local"):
            versions.resolve(repository, tag)


@pytest.mark.parametrize("tag", ["v1.2.3", "v1.2.4rc1", None])
def test_cli_distributions_require_the_matching_core(versions, repository, tmp_path_factory, tag):
    cli = repository / "packages/cli"
    cli.mkdir(parents=True)
    source = ROOT / "packages/cli"
    for name in ("pyproject.toml", "hatch_build.py", "README.md", "LICENSE"):
        shutil.copyfile(source / name, cli / name)
    package = cli / "wenyi_cli"
    package.mkdir()
    (package / "__init__.py").touch()
    git(repository, "add", "packages")
    git(repository, "-c", "core.hooksPath=/dev/null", "commit", "-m", "Add CLI package")
    if tag:
        git(repository, "tag", "-f", tag)
    expected = versions.resolve(repository, tag or "")["python"]

    def build(directory, output, *args):
        subprocess.run(
            [sys.executable, "-I", "-m", "hatchling", "build", "-d", str(output), *args],
            cwd=directory,
            check=True,
        )

    def verify(metadata):
        headers = BytesParser().parsebytes(metadata, headersonly=True)
        assert Version(headers["Version"]) == Version(expected)
        requirements = [Requirement(value) for value in headers.get_all("Requires-Dist", [])]
        core = [req for req in requirements if req.name == "wenyi-core"]
        assert core == [Requirement(f"wenyi-core=={expected}")]

    dist = repository / "dist"
    build(cli, dist)
    (sdist,) = dist.glob("*.tar.gz")
    extracted = tmp_path_factory.mktemp("cli-sdist")
    with tarfile.open(sdist) as archive:
        archive.extractall(extracted, filter="data")
    (unpacked,) = extracted.iterdir()
    verify((unpacked / "PKG-INFO").read_bytes())
    rebuilt = extracted / "rebuilt"
    build(unpacked, rebuilt, "-t", "wheel")
    for output in (dist, rebuilt):
        (wheel,) = output.glob("*.whl")
        with zipfile.ZipFile(wheel) as archive:
            (metadata,) = (name for name in archive.namelist() if name.endswith("/METADATA"))
            verify(archive.read(metadata))


def test_desktop_bundle_includes_native_icons_for_every_platform():
    project = ROOT / "apps/desktop"
    config = json.loads((project / "tauri.conf.json").read_text())
    icons = {Path(path).suffix: project / path for path in config["bundle"]["icon"]}
    signatures = {".png": b"\x89PNG\r\n\x1a\n", ".ico": b"\x00\x00\x01\x00", ".icns": b"icns"}
    assert signatures.keys() <= icons.keys()
    for suffix, signature in signatures.items():
        assert icons[suffix].read_bytes().startswith(signature)
    # macOS needs a real icon container, including the high-resolution artwork.
    data = icons[".icns"].read_bytes()
    assert int.from_bytes(data[4:8], "big") == len(data)
    cursor = 8
    types = set()
    while cursor < len(data):
        kind = data[cursor : cursor + 4]
        size = int.from_bytes(data[cursor + 4 : cursor + 8], "big")
        assert 8 < size <= len(data) - cursor
        types.add(kind)
        cursor += size
    assert cursor == len(data)
    assert {b"ic09", b"ic10"} <= types


def test_cli_zip_preserves_executable_mode(tmp_path):
    binary = tmp_path / "wenyi"
    binary.write_bytes(b"#!/bin/sh\nexit 0\n")
    target = tmp_path / "cli.zip"
    script("package_release").cli_archive(binary, target)
    with zipfile.ZipFile(target) as archive:
        assert archive.read("LICENSE") == (ROOT / "LICENSE").read_bytes()
        assert (
            archive.read("THIRD_PARTY_NOTICES.md")
            == (ROOT / "packages/core/THIRD_PARTY_NOTICES.md").read_bytes()
        )
        info = archive.getinfo("wenyi")
        assert info.create_system == 3
        assert stat.S_IMODE(info.external_attr >> 16) == 0o755
        assert archive.read(info) == binary.read_bytes()
    if os.name == "posix":
        # Python's extract intentionally ignores permissions; normal unzip honors them.
        import shutil

        if shutil.which("unzip"):
            subprocess.run(["unzip", str(target), "-d", str(tmp_path / "extracted")], check=True)
            subprocess.run([str(tmp_path / "extracted/wenyi")], check=True)


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "missing",
        "stale",
        "undeclared",
        "wrong-license",
        "missing-stdlib",
        "extra-dll",
        "missing-vocabulary",
    ],
)
def test_core_wheel_requires_its_license_texts_and_resources(tmp_path, monkeypatch, fault):
    verifier = script("check_wheel_resources")
    monkeypatch.setattr(verifier, "ROOT", tmp_path)
    (tmp_path / "LICENSE").write_bytes(b"first-party license")
    resources = ["wenyi_core/i18n/data/example.txt", "wenyi_core/text/vocabulary/example.tiktoken"]
    for resource in resources:
        data = tmp_path / "packages/core" / resource
        data.parent.mkdir(parents=True)
        data.write_bytes(b"resource")
    notice = "THIRD_PARTY_NOTICES.md"
    (tmp_path / "packages/core" / notice).write_bytes(b"upstream license and copyright")
    wheel = tmp_path / "wenyi_core-1.0-cp310-abi3-linux_x86_64.whl"
    info = "wenyi_core-1.0.dist-info"
    expression = "MIT" if fault == "wrong-license" else "GPL-3.0-only"
    with zipfile.ZipFile(wheel, "w") as archive:
        for resource in resources[: 1 if fault == "missing-vocabulary" else None]:
            archive.writestr(resource, b"resource")
        archive.writestr("wenyi_core/formats/markup/_epub_native.abi3.so", b"extension")
        for name in ("COPYRIGHT-library.html", "licenses/MIT.txt", "licenses/Apache-2.0.txt"):
            if fault != "missing-stdlib":
                archive.writestr(f"wenyi_core/_licenses/rust-std/{name}", b"toolchain notices")
        if fault == "extra-dll":
            archive.writestr("wenyi_core.libs/unreviewed.dll", b"unexpected")
        archive.writestr(
            f"{info}/METADATA",
            f"Name: wenyi-core\nLicense-Expression: {expression}\nLicense-File: LICENSE\n"
            + ("" if fault == "undeclared" else f"License-File: {notice}\n"),
        )
        archive.writestr(f"{info}/licenses/LICENSE", b"first-party license")
        if fault != "missing":
            archive.writestr(
                f"{info}/licenses/{notice}",
                b"only an SPDX list" if fault == "stale" else b"upstream license and copyright",
            )
    if fault is None:
        verifier.verify_wheel(wheel, "wenyi-core")
    else:
        with pytest.raises((ValueError, KeyError)):
            verifier.verify_wheel(wheel, "wenyi-core")


@pytest.mark.parametrize("version", ["1.2.3", "1.2.4-rc.1", "1.2.4-dev.17+gabc"])
def test_desktop_assets_are_installers_not_bare_binaries(tmp_path, version):
    source = tmp_path / "bundle"
    source.mkdir()
    for directory, name in [
        ("appimage", f"Wenyi Desktop_{version}_amd64.AppImage"),
        ("deb", f"Wenyi Desktop_{version}_amd64.deb"),
        ("rpm", f"Wenyi Desktop-{version}-1.x86_64.rpm"),
    ]:
        (source / directory).mkdir()
        (source / directory / name).write_bytes(b"synthetic package")
    for name in ["wenyi-desktop", "wenyi-desktop.exe", "Wenyi.app.tar.gz"]:
        (source / name).write_bytes(b"synthetic package")
    stem = f"wenyi-desktop-{version}-linux-x64"
    collector = script("package_release")
    outputs = collector.desktop_assets(
        source, tmp_path / "assets", version, "linux-x64", "Wenyi Desktop"
    )
    assert {p.name for p in outputs} == {stem + ext for ext in (".AppImage", ".deb", ".rpm")}
    old = source / "deb/Wenyi Desktop_0.0.1_amd64.deb"
    old.write_bytes(b"old")
    repeated = collector.desktop_assets(
        source, tmp_path / "fresh-assets", version, "linux-x64", "Wenyi Desktop"
    )
    assert all(path.read_bytes() == b"synthetic package" for path in repeated)
    assert old.read_bytes() == b"old"


def test_windows_installers_remain_direct_files(tmp_path):
    source = tmp_path / "bundle"
    for directory, name in [
        ("nsis", "Wenyi Desktop_1.2.3_x64-setup.exe"),
        ("msi", "Wenyi Desktop_1.2.3_x64.msi"),
        ("dmg", "Wenyi Desktop_1.2.3_aarch64.dmg"),
    ]:
        (source / directory).mkdir(parents=True)
        (source / directory / name).write_bytes(b"installer")
    outputs = script("package_release").desktop_assets(
        source, tmp_path / "assets", "1.2.3", "windows-x64", "Wenyi Desktop"
    )
    assert [p.name for p in outputs] == ["wenyi-desktop-1.2.3-windows-x64.exe"]
    assert all(p.read_bytes() == b"installer" for p in outputs)


@pytest.mark.parametrize(
    ("platform", "arch", "other_arch"),
    [("macos-arm64", "aarch64", "x64"), ("macos-x64", "x64", "aarch64")],
)
def test_macos_collects_only_the_requested_dmg(tmp_path, platform, arch, other_arch):
    source = tmp_path / "bundle"
    (source / "dmg").mkdir(parents=True)
    (source / f"dmg/Wenyi Desktop_1.2.3_{arch}.dmg").write_bytes(b"installer")
    (source / f"dmg/Wenyi Desktop_0.0.1_{arch}.dmg").write_bytes(b"old")
    (source / f"dmg/Wenyi Desktop_1.2.3_{other_arch}.dmg").write_bytes(b"other architecture")
    outputs = script("package_release").desktop_assets(
        source, tmp_path / "assets", "1.2.3", platform, "Wenyi Desktop"
    )
    assert [p.name for p in outputs] == [f"wenyi-desktop-1.2.3-{platform}.dmg"]
    assert outputs[0].read_bytes() == b"installer"


@pytest.mark.parametrize(
    ("platform", "other_arch"), [("macos-arm64", "x64"), ("macos-x64", "aarch64")]
)
def test_macos_cannot_collect_other_architecture(tmp_path, platform, other_arch):
    source = tmp_path / "bundle"
    (source / "dmg").mkdir(parents=True)
    (source / f"dmg/Wenyi Desktop_1.2.3_{other_arch}.dmg").write_bytes(b"other architecture")
    with pytest.raises(ValueError, match=f"Missing {platform} 1.2.3"):
        script("package_release").desktop_assets(
            source, tmp_path / "assets", "1.2.3", platform, "Wenyi Desktop"
        )
    assert not (tmp_path / "assets").exists()


def test_collector_does_not_mix_previous_output_with_this_release(tmp_path):
    source = tmp_path / "bundle/nsis"
    source.mkdir(parents=True)
    (source / "Wenyi Desktop_1.2.3_x64-setup.exe").write_bytes(b"new")
    output = tmp_path / "assets"
    output.mkdir()
    previous = output / "wenyi-desktop-0.0.1-windows-x64.exe"
    previous.write_bytes(b"old")
    with pytest.raises(ValueError, match="unrelated assets"):
        script("package_release").desktop_assets(
            source.parent, output, "1.2.3", "windows-x64", "Wenyi Desktop"
        )
    assert list(output.iterdir()) == [previous]
    assert previous.read_bytes() == b"old"


def test_desktop_assets_cannot_relabel_an_old_version(tmp_path):
    source = tmp_path / "bundle"
    (source / "nsis").mkdir(parents=True)
    (source / "nsis/Wenyi Desktop_0.0.1_x64-setup.exe").write_bytes(b"old installer")
    with pytest.raises(ValueError, match="Missing windows-x64 9.9.9"):
        script("package_release").desktop_assets(
            source, tmp_path / "assets", "9.9.9", "windows-x64", "Wenyi Desktop"
        )
    assert not (tmp_path / "assets").exists()


def test_partial_linux_build_is_not_published(tmp_path):
    source = tmp_path / "bundle"
    (source / "appimage").mkdir(parents=True)
    (source / "appimage/Wenyi Desktop_1.2.3_amd64.AppImage").write_bytes(b"installer")
    with pytest.raises(ValueError, match="Missing linux-x64 1.2.3"):
        script("package_release").desktop_assets(
            source, tmp_path / "assets", "1.2.3", "linux-x64", "Wenyi Desktop"
        )
    assert not (tmp_path / "assets").exists()


def test_empty_desktop_bundle_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="Missing windows-x64 1.2.3"):
        script("package_release").desktop_assets(
            tmp_path, tmp_path / "assets", "1.2.3", "windows-x64", "Wenyi Desktop"
        )


def test_sidecar_rebuilds_local_packages_instead_of_reusing_cached_wheels(monkeypatch):
    sidecar = script("desktop_sidecar")
    commands = []
    monkeypatch.setattr(sidecar.sys, "argv", ["desktop_sidecar.py"])
    monkeypatch.setattr(
        sidecar.subprocess, "run", lambda command, **kwargs: commands.append(command)
    )
    sidecar.main()
    sync = commands[0]
    assert sync[:2] == ["uv", "sync"]
    for package in ("wenyi-core", "wenyi-backend", "wenyi-desktop"):
        assert ("--reinstall-package", package) in set(zip(sync, sync[1:]))


def test_sidecar_smoke_test_uses_a_private_user_profile(monkeypatch, tmp_path):
    sidecar = script("desktop_sidecar")
    real = tmp_path / "real-profile"
    monkeypatch.setenv("HOME", str(real))
    monkeypatch.setenv("USERPROFILE", str(real))
    monkeypatch.setenv("XDG_DATA_HOME", str(real / "data"))
    launches = []

    def launch(executable, workspace, env, *, failed_stage=None, failure_code=None):
        profile = Path(env["HOME"])
        assert profile.is_dir() and workspace.parent == profile.parent
        launches.append((env, failed_stage, failure_code))

    monkeypatch.setattr(sidecar, "smoke_launch", launch)
    expected = "1.2.3rc1.dev4+g123"
    sidecar.smoke_test(tmp_path / "wenyi-engine", expected)
    assert [
        (env["WENYI_DESKTOP_ENGINE_VERSION"], stage, code) for env, stage, code in launches
    ] == [
        (expected, None, None),
        (expected, "runtime", None),
        (f"{expected}.otherbuild", "application", "version_mismatch"),
    ]
    for env, _, _ in launches:
        # The engine resolves the shared catalog from these, so none may name the real one.
        assert env["HOME"] == env["USERPROFILE"] != str(real)
        assert "XDG_DATA_HOME" not in env


@pytest.mark.parametrize("dockerfile", ["Dockerfile.api", "Dockerfile.api.buildx"])
def test_web_images_do_not_reuse_cached_local_package_versions(dockerfile):
    text = (ROOT / "docker" / dockerfile).read_text().replace("\\\n", " ")
    commands = re.findall(r"uv sync [^&;\n]+", text)
    assert len(commands) == 1
    for command in commands:
        assert "--no-cache" in command or all(
            f"--reinstall-package {package}" in command
            for package in ("wenyi-core", "wenyi-backend", "wenyi-api")
        )


def test_workflows_separate_components():
    import yaml

    for component, file in [("cli", "build.yml"), ("desktop", "desktop.yml")]:
        document = yaml.load(
            (ROOT / ".github/workflows" / file).read_text(), Loader=yaml.BaseLoader
        )
        assert component in document["name"].lower()
        assert component in document["run-name"].lower()
        assert "tag" in document["on"]["workflow_dispatch"]["inputs"]
        assert document["on"]["release"]["types"] == ["published"]
        text = str(document)
        assert f"wenyi-{component}-SHA256SUMS.txt" in text
        assert "--clobber" not in text
        assert "tag_name" in text
        assert "tar.gz" not in text
        expected = "github.event_name == 'release'"
        if component == "desktop":
            expected += " || (github.event_name == 'workflow_dispatch' && inputs.publish)"
        assert document["jobs"]["release"]["if"] == expected


@pytest.mark.parametrize(
    ("tag", "published_stable", "gh_exit_code", "accepted"),
    [
        ("v1.5.0", "true", 0, True),
        ("1.5.0", "true", 0, True),
        ("", "true", 0, False),
        ("main", "true", 0, False),
        ("v1.5.0rc1", "true", 0, False),
        ("v01.5.0", "true", 0, False),
        ("v1.5.0", "false", 0, False),
        ("v1.5.0", "true", 1, False),
    ],
)
def test_desktop_rebuild_preflight_requires_an_existing_stable_release(
    tag, published_stable, gh_exit_code, accepted
):
    import yaml

    document = yaml.load(
        (ROOT / ".github/workflows/desktop.yml").read_text(), Loader=yaml.BaseLoader
    )
    preflight = next(
        step
        for step in document["jobs"]["plan"]["steps"]
        if step.get("name") == "Validate published release rebuild"
    )
    assert preflight["shell"] == "bash"
    assert "--json isDraft,isPrerelease" in preflight["run"]
    bash = "bash"
    if os.name == "nt":
        # PATH may resolve bash to the WSL launcher rather than Git for Windows.
        git_root = Path(git(ROOT, "--exec-path")).parents[2]
        git_bash = git_root / "bin" / "bash.exe"
        if not git_bash.is_file():
            pytest.skip("Git for Windows Bash is required for workflow checks")
        bash = str(git_bash)
    # Override gh in this shell so the actual workflow guard runs entirely offline.
    fake_gh = 'gh() { printf "%s\\n" "$PUBLISHED_STABLE"; return "$GH_EXIT_CODE"; }\n'
    shell_script = "printf '%s\\n' workflow-guard-started\n" + fake_gh + preflight["run"]
    result = subprocess.run(
        [bash, "-eu", "-c", shell_script],
        env={
            **os.environ,
            "TAG": tag,
            "PUBLISHED_STABLE": published_stable,
            "GH_EXIT_CODE": str(gh_exit_code),
        },
        text=True,
        capture_output=True,
    )
    # A shell-launch failure must not pass as an expected admission rejection.
    assert "workflow-guard-started\n" in result.stdout, result.stdout + result.stderr
    assert (result.returncode == 0) is accepted, result.stdout + result.stderr


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_desktop_backend_suite_restores_tag_after_portable_flag_check(
    tmp_path, monkeypatch, legacy, fails, newline
):
    import yaml

    document = yaml.load(
        (ROOT / ".github/workflows/desktop.yml").read_text(), Loader=yaml.BaseLoader
    )
    step = next(
        step
        for step in document["jobs"]["local-package"]["steps"]
        if step.get("name") == "Desktop backend suite"
    )
    assert step["shell"] == "bash"
    assert step["run"].startswith("uv run --no-sync python - <<'PY'\n")
    program = step["run"].split("\n", 1)[1].rsplit("\nPY", 1)[0]
    path = tmp_path / "apps/desktop/backend/tests/test_desktop_entry.py"
    path.parent.mkdir(parents=True)
    assertion = (
        b"assert observed == [1]" if legacy else b"assert len(observed) == 1 and observed[0] != 0"
    )
    original = newline.join([b"def check_flag(observed):", b"    " + assertion, b""])
    path.write_bytes(original)
    monkeypatch.chdir(tmp_path)
    calls = []

    def run(command, *, check):
        calls.append(command)
        assert check is True
        namespace = {}
        exec(compile(path.read_bytes(), str(path), "exec"), namespace)
        for value in (1, 4):
            namespace["check_flag"]([value])
        for observed in ([], [0], [1, 4]):
            with pytest.raises(AssertionError):
                namespace["check_flag"](observed)
        if fails:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", run)
    if fails:
        with pytest.raises(subprocess.CalledProcessError):
            exec(compile(program, "desktop-backend-workflow", "exec"), {})
    else:
        exec(compile(program, "desktop-backend-workflow", "exec"), {})
    assert calls == [
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-n",
            "auto",
            "--dist",
            "loadgroup",
            "apps/desktop/backend/tests",
        ]
    ]
    assert path.read_bytes() == original


@pytest.mark.parametrize("file", ["tests.yml", "build.yml", "desktop.yml"])
def test_workflows_use_main_as_the_only_trunk(file):
    import yaml

    document = yaml.load((ROOT / ".github/workflows" / file).read_text(), Loader=yaml.BaseLoader)
    events = document["on"]
    assert events["pull_request"]["branches"] == ["main"]
    if file == "tests.yml":
        assert events["push"]["branches"] == ["main"]
        assert "paths" not in events["pull_request"]
        assert "paths-ignore" not in events["pull_request"]
    elif file == "desktop.yml":
        # The desktop workflow listens to main only to warm the Rust caches, but
        # the packaging job must never run there: four runners would burn on
        # artefacts nobody consumes.
        assert events["push"]["branches"] == ["main"]
        jobs = document["jobs"]
        assert jobs["local-package"]["if"] == "github.event_name != 'push'"
        assert jobs["cargo-warm"]["if"] == "github.event_name == 'push'"
    else:
        assert "push" not in events


def test_desktop_workflow_builds_native_macos_installers_and_updates():
    import json

    import yaml

    document = yaml.load(
        (ROOT / ".github/workflows/desktop.yml").read_text(), Loader=yaml.BaseLoader
    )
    jobs = document["jobs"]
    # The platform list is produced by the plan job so a pull request can run a
    # reduced subset; the full list is the non-pull-request branch of that step.
    plan_step = next(step for step in jobs["plan"]["steps"] if step.get("id") == "set")
    script = plan_step["run"]
    lines = script.splitlines()
    # The outer if/else picks the event; the inner one only picks the Linux tier.
    outer_else = next(i for i, line in enumerate(lines) if line.strip() == "else")
    full_line = next(line for line in lines[outer_else:] if "matrix='" in line)
    matrix_json = full_line.split("matrix='", 1)[1].rsplit("'", 1)[0]
    matrix = {entry["platform"]: entry for entry in json.loads(matrix_json)}
    assert set(matrix) == {"windows-x64", "linux-x64", "macos-arm64", "macos-x64"}
    for platform, runner in [("macos-arm64", "macos-15"), ("macos-x64", "macos-15-intel")]:
        assert matrix[platform]["os"] == runner
        assert matrix[platform]["bundles"] == "dmg"
        assert matrix[platform]["signed_bundles"] == "dmg,app"

    # A pull request keeps one Linux leg, and its tier follows the changed paths:
    # desktop changes need the full packaging run, business code does not.
    pr_lines = lines[:outer_else]
    pr_block = "\n".join(pr_lines)
    assert "tier=full" in pr_block and "tier=test" in pr_block
    assert "$DESKTOP_CHANGED" in pr_block
    assert '\\"platform\\":\\"linux-x64\\",\\"tier\\":\\"${tier}\\' in pr_block
    assert "windows-x64" in pr_block and "smoke" in pr_block
    # The filter must cover every path the packaging path consumes, including
    # this workflow file so a change to the tiering itself still builds fully.
    filters = next(
        step["with"]["filters"] for step in jobs["plan"]["steps"] if step.get("id") == "filter"
    )
    for expected in (
        "apps/desktop/**",
        "scripts/dev/desktop*",
        "scripts/release/desktop_updates.py",
        "package.json",
        "pnpm-lock.yaml",
        ".github/workflows/desktop.yml",
    ):
        assert expected in filters, expected

    job = jobs["local-package"]
    assert job["needs"] == "plan"
    assert "needs.plan.outputs.matrix" in job["strategy"]["matrix"]
    build = next(
        step["run"]
        for step in job["steps"]
        if step.get("run", "").startswith("pnpm desktop:build ")
    )
    assert (
        "steps.updater.outputs.signed == 'true' && matrix.signed_bundles || matrix.bundles"
    ) in build


def test_cli_workflow_builds_every_platform_on_release_only():
    import json

    import yaml

    document = yaml.load((ROOT / ".github/workflows/build.yml").read_text(), Loader=yaml.BaseLoader)
    jobs = document["jobs"]
    # The platform list comes from the plan job so a pull request builds only one
    # leg; the full list is the else branch, used by release and dispatch.
    script = jobs["plan"]["steps"][0]["run"]
    pr_block = script.split("if", 1)[1].split("else", 1)[0]
    full_block = script.split("else", 1)[1].split("fi", 1)[0]
    pr_matrix = json.loads(pr_block.split("matrix='", 1)[1].rsplit("'", 1)[0])
    full_matrix = json.loads(full_block.split("matrix='", 1)[1].rsplit("'", 1)[0])

    # A pull request keeps exactly one packaging signal on the cheapest runner.
    assert [leg["platform"] for leg in pr_matrix] == ["linux-x64"]
    assert pr_matrix[0]["runner"] == "ubuntu-latest"

    # A release still builds every platform with its original runner and checks.
    by_platform = {leg["platform"]: leg for leg in full_matrix}
    assert set(by_platform) == {
        "windows-x64",
        "linux-x64",
        "linux-arm64",
        "macos-arm64",
        "macos-x64",
    }
    expected = {
        "windows-x64": ("windows-latest", "expected_machine", "8664"),
        "linux-x64": ("ubuntu-latest", "expected_arch", "x86-64"),
        "linux-arm64": ("ubuntu-24.04-arm", "expected_arch", "aarch64"),
        "macos-arm64": ("macos-15", "expected_arch", "arm64"),
        "macos-x64": ("macos-15-intel", "expected_arch", "x86_64"),
    }
    for platform, (runner, key, value) in expected.items():
        assert by_platform[platform]["runner"] == runner
        assert by_platform[platform][key] == value
        assert by_platform[platform]["binary"].startswith("./dist/wenyi")

    # The build job consumes the plan output and keeps failing fast.
    job = jobs["build"]
    assert job["needs"] == "plan"
    assert "needs.plan.outputs.matrix" in job["strategy"]["matrix"]
    assert job["strategy"]["fail-fast"] == "false"
    # Publishing still waits on the build job.
    assert jobs["release"]["needs"] == "build"


def test_pypi_workflow_only_publishes_verified_release_artifacts():
    import yaml

    document = yaml.load(
        (ROOT / ".github/workflows/publish-pypi.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert document["on"]["release"]["types"] == ["published"]
    assert document["on"]["pull_request"]["branches"] == ["main"]
    assert "tag" in document["on"]["workflow_dispatch"]["inputs"]
    assert "push" not in document["on"]
    assert document["permissions"] == {"contents": "read"}
    assert document["concurrency"]["cancel-in-progress"] == "false"

    build = document["jobs"]["build"]
    assert "id-token" not in build.get("permissions", {})
    checkout = next(step for step in build["steps"] if "actions/checkout@" in step.get("uses", ""))
    assert checkout["with"]["fetch-depth"] == "0"
    assert checkout["with"]["persist-credentials"] == "false"
    assert "github.event.release.tag_name" in checkout["with"]["ref"]
    identity = next(step for step in build["steps"] if step.get("id") == "version")
    assert "scripts/release/release_version.py" in identity["run"]
    assert "github.event.release.tag_name" in identity["env"]["WENYI_BUILD_TAG"]

    commands = "\n".join(step.get("run", "") for step in build["steps"])
    for package in ("wenyi-core", "wenyi-cli"):
        assert f"uv build --no-sources --package {package} --out-dir dist/pypi" in commands
    assert "--all-packages" not in commands
    assert "check_wheel_resources.py dist/pypi" in commands
    assert "core_native_notices.py --check" in commands
    assert "for extension in whl tar.gz" in commands
    assert "uv export --locked --package wenyi-cli --no-dev --no-emit-workspace" in commands
    assert 'uv pip install --python "$environment/bin/python" --offline --no-index' in commands
    assert ' "$distributions"/wenyi_cli-*."$extension"' in commands
    assert "uv pip check" in commands
    assert "version(package)" in commands
    assert '"$environment/bin/python" -I scripts/release/smoke_document_formats.py' in commands
    assert '"$environment/bin/wenyi" languages' in commands
    assert "uv publish" not in commands

    wheels = document["jobs"]["wheels"]
    assert wheels["needs"] == "build"
    wheel_builder = next(
        step for step in wheels["steps"] if "cibuildwheel@" in step.get("uses", "")
    )
    assert wheel_builder["with"]["package-dir"] == "${{ steps.core.outputs.sdist }}"
    assert wheel_builder["env"]["CIBW_BUILD"] == "cp310-*"
    assert "wenyi_core.formats.markup._epub_native" in wheel_builder["env"]["CIBW_TEST_COMMAND"]
    assert any(
        "check_wheel_resources.py wheelhouse" in step.get("run", "") for step in wheels["steps"]
    )
    assert document["jobs"]["publish-core"]["needs"] == ["build", "wheels"]
    assert "secrets." not in str(document)
    producer = next(
        step for step in build["steps"] if "actions/upload-artifact@" in step.get("uses", "")
    )
    for job in ("publish-core", "publish-cli"):
        publish = document["jobs"][job]
        assert publish["if"] == (
            "github.event_name == 'release' && github.repository == 'BigDawnGhost/wenyi'"
        )
        assert publish["permissions"] == {"id-token": "write"}
        assert not any("actions/checkout@" in step.get("uses", "") for step in publish["steps"])
        upload = next(
            step["run"] for step in publish["steps"] if "uv publish" in step.get("run", "")
        )
        assert "--trusted-publishing always" in upload
        assert "--check-url https://pypi.org/simple/" in upload
        consumer = next(
            step
            for step in publish["steps"]
            if "actions/download-artifact@" in step.get("uses", "")
        )
        if job == "publish-core":
            assert consumer["with"]["pattern"] == "pypi-*"
            assert consumer["with"]["merge-multiple"] == "true"
        else:
            assert producer["with"]["name"] == consumer["with"]["name"]


def test_pypi_pending_publishers_have_distinct_package_identities():
    import yaml

    document = yaml.load(
        (ROOT / ".github/workflows/publish-pypi.yml").read_text(), Loader=yaml.BaseLoader
    )
    publishers = {name: job for name, job in document["jobs"].items() if name.startswith("publish")}
    assert set(publishers) == {"publish-core", "publish-cli"}
    core, cli = publishers["publish-core"], publishers["publish-cli"]
    assert core["environment"]["name"] == "pypi"
    assert cli["environment"]["name"] == "pypi-cli"
    assert cli["needs"] == ["build", "publish-core"]
    for package, job in (("wenyi_core", core), ("wenyi_cli", cli)):
        uploads = [step["run"] for step in job["steps"] if "uv publish" in step.get("run", "")]
        assert len(uploads) == 1
        assert uploads[0].count("uv publish") == 1
        assert f"dist/pypi/{package}-*" in uploads[0]
