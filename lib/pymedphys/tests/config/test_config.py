# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Reading a PyMedPhys ``config.toml`` and following its ``redirect`` entries."""

import contextlib
import functools
import os
import pathlib
import stat

from pymedphys._imports import pytest

from pymedphys import _config


def _write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _redirect(path: pathlib.Path, target) -> pathlib.Path:
    return _write(path, f"redirect = '{target}'\n")


# Python's default on Western European versions of Windows, unless its UTF-8 mode
# is on, whatever the platform; a call that names an encoding overrides it.
_open_in_cp1252 = functools.partial(open, encoding="cp1252")


@pytest.fixture(name="ansi_code_page")
def fixture_ansi_code_page(monkeypatch):
    monkeypatch.setattr(_config, "open", _open_in_cp1252, raising=False)


def test_config_without_a_redirect_is_returned(tmp_path):
    _write(tmp_path / "config.toml", "site = 'here'\n")

    assert _config.get_config(tmp_path) == {"site": "here"}


def test_absolute_redirects_are_followed_in_turn(tmp_path):
    final = _write(tmp_path / "shared" / "final.toml", "site = 'there'\n")
    middle = _redirect(tmp_path / "middle" / "config.toml", final)
    _redirect(tmp_path / "config.toml", middle)

    assert _config.get_config(tmp_path) == {"site": "there"}


def test_relative_redirect_is_resolved_beside_its_config(tmp_path, monkeypatch):
    _write(tmp_path / "home" / "shared" / "config.toml", "site = 'there'\n")
    _redirect(tmp_path / "home" / "config.toml", "shared/config.toml")
    # A file at the same relative path from the working directory must not
    # be the one that is read.
    _write(tmp_path / "elsewhere" / "shared" / "config.toml", "site = 'wrong'\n")
    monkeypatch.chdir(tmp_path / "elsewhere")

    assert _config.get_config(tmp_path / "home") == {"site": "there"}


def test_redirect_to_itself_raises(tmp_path):
    _redirect(tmp_path / "config.toml", tmp_path / "config.toml")

    with pytest.raises(ValueError, match="redirect loop"):
        _config.get_config(tmp_path)


def test_redirect_cycle_raises(tmp_path):
    first = tmp_path / "config.toml"
    second = tmp_path / "other" / "config.toml"
    _redirect(first, second)
    _redirect(second, "../config.toml")

    with pytest.raises(ValueError, match="redirect loop"):
        _config.get_config(tmp_path)


def test_config_path_without_a_config_is_the_default_location(tmp_path):
    assert _config.get_config_path(tmp_path) == tmp_path / "config.toml"


def test_config_path_is_the_file_redirected_to(tmp_path):
    final = _write(tmp_path / "shared" / "final.toml", "site = 'there'\n")
    middle = _redirect(tmp_path / "middle" / "config.toml", final)
    _redirect(tmp_path / "config.toml", middle)

    assert _config.get_config_path(tmp_path) == final


def test_config_path_may_be_a_redirect_target_not_yet_created(tmp_path):
    _redirect(tmp_path / "config.toml", "shared/config.toml")

    assert _config.get_config_path(tmp_path) == tmp_path / "shared" / "config.toml"


def test_save_rechecks_intermediate_redirects_even_when_target_is_unchanged(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(_config, "config_dir_path", lambda: tmp_path)
    target = _write(tmp_path / "final.toml", "version = 1\n")
    root = _redirect(tmp_path / "config.toml", "final.toml")
    middle = _redirect(tmp_path / "another.toml", "final.toml")
    held = []
    lock = _config.exclusive_lock

    @contextlib.contextmanager
    def insert_redirect_before_first_lock(path):
        if not held:
            _redirect(root, middle.name)
        with lock(path):
            held.append(path.name)
            try:
                yield
            finally:
                held.pop()

    monkeypatch.setattr(_config, "exclusive_lock", insert_redirect_before_first_lock)
    with _config.config_for_update() as (path, config):
        assert path == target
        assert held == [".another.toml.lock", ".config.toml.lock", ".final.toml.lock"]
        config["version"] = 2
        _config.save_config(path, config)

    assert not held
    assert _config.get_config() == {"version": 2}


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory permissions only")
def test_new_config_directory_is_private(tmp_path, monkeypatch):
    config_dir = tmp_path / ".pymedphys"
    monkeypatch.setattr(_config, "config_dir_path", lambda: config_dir)

    assert _config.get_config_dir() == config_dir
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory permissions only")
def test_existing_config_directory_permissions_are_preserved(tmp_path, monkeypatch):
    config_dir = tmp_path / ".pymedphys"
    config_dir.mkdir()
    config_dir.chmod(0o750)
    monkeypatch.setattr(_config, "config_dir_path", lambda: config_dir)

    assert _config.get_config_dir() == config_dir
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o750


# TOML v1.0.0: "A TOML file must be a valid UTF-8 encoded Unicode document."
# The UTF-8 encoding of "Á" ends in the byte 0x81, which cp1252, the ANSI code
# page of Western European versions of Windows, leaves undefined.
@pytest.mark.usefixtures("ansi_code_page")
def test_non_ascii_text_is_read_as_utf8(tmp_path):
    _write(
        tmp_path / "config.toml",
        "[[site]]\nname = 'Hôpital'\n\n[[site]]\nname = 'Ávila'\n",
    )

    assert _config.get_config(tmp_path) == {
        "site": [{"name": "Hôpital"}, {"name": "Ávila"}]
    }


@pytest.mark.usefixtures("ansi_code_page")
def test_redirect_to_a_non_ascii_folder_is_followed(tmp_path):
    shared = _write(tmp_path / "José" / "config.toml", "site = 'shared'\n")
    _redirect(tmp_path / "config.toml", shared)

    assert _config.get_config_path(tmp_path) == shared
    assert _config.get_config(tmp_path) == {"site": "shared"}


@pytest.mark.usefixtures("ansi_code_page")
def test_byte_order_mark_is_not_read_as_part_of_the_first_key(tmp_path):
    # Notepad's "UTF-8 with BOM" and Windows PowerShell 5.1 begin UTF-8 files
    # with a byte-order mark.
    shared = _write(tmp_path / "shared" / "config.toml", "\ufeffsite = 'shared'\n")
    _write(tmp_path / "config.toml", f"\ufeffredirect = '{shared}'\n")

    assert _config.get_config(tmp_path) == {"site": "shared"}


@pytest.mark.usefixtures("ansi_code_page")
def test_relative_redirects_with_byte_order_marks(tmp_path):
    _write(tmp_path / "config.toml", "\ufeffredirect = 'José/site.toml'\n")
    _write(tmp_path / "José/site.toml", "\ufeffredirect = 'Ávila.toml'\n")
    target = _write(tmp_path / "José/Ávila.toml", "\ufeffname = 'Hôpital'\n")

    assert _config.get_config_path(tmp_path) == target
    assert _config.get_config(tmp_path) == {"name": "Hôpital"}


@pytest.mark.usefixtures("ansi_code_page")
@pytest.mark.parametrize(("legacy", "decoded"), [(b"\xf4", None), (b"\xc2\xa3", "£")])
def test_migrate_windows_1252_from_the_original_bytes(tmp_path, legacy, decoded):
    path = tmp_path / "config.toml"
    original = b"name = '" + legacy + b"'\n"
    path.write_bytes(original)
    if decoded is None:
        with pytest.raises(UnicodeDecodeError):
            _config.get_config(tmp_path)
    else:
        assert _config.get_config(tmp_path) == {"name": decoded}

    path.write_text(original.decode("cp1252"), encoding="utf-8")
    assert _config.get_config(tmp_path) == {"name": legacy.decode("cp1252")}


@pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions only")
def test_replacement_preserves_permissions_and_symlinks(tmp_path):
    path = tmp_path / "config.toml"
    target = tmp_path / "shared" / "settings.toml"
    path.symlink_to(target)
    _config.save_config(path, {"version": 0})
    assert path.is_symlink()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

    target.chmod(0o640)
    _config.save_config(path, {"version": 1})
    assert path.is_symlink()
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert _config.get_config(tmp_path) == {"version": 1}


def test_replacement_refuses_to_split_hard_links(tmp_path):
    path = _write(tmp_path / "config.toml", "version = 0\n")
    other = tmp_path / "shared.toml"
    other.hardlink_to(path)
    with pytest.raises(ValueError, match="hard links"):
        _config.save_config(path, {"version": 1})
    assert path.samefile(other)
    assert _config.get_config(tmp_path) == {"version": 0}
