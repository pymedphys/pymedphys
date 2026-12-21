# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import contextlib
import os
import pathlib
import tempfile

from pymedphys._imports import toml

from pymedphys._utilities.filesystem import exclusive_lock

is_cli = False


def config_dir_path() -> pathlib.Path:
    """Return the path of the PyMedPhys configuration directory, without creating it."""
    return pathlib.Path.home().joinpath(".pymedphys")


def get_config_dir() -> pathlib.Path:
    config_dir = config_dir_path()
    # A newly created per-user configuration directory should not be
    # traversable by other local users. Keep existing modes unchanged for
    # installations that deliberately share a configuration directory.
    config_dir.mkdir(mode=0o700, exist_ok=True)

    return config_dir


def get_config_path(path=None) -> pathlib.Path:
    """Return the config file that ``get_config`` reads, following redirects.

    The returned file does not exist when there is no config yet, or when
    the last redirect points at a file that has not been created.
    """
    if path is None:
        path = get_config_dir()

    path = pathlib.Path(path)

    config_path: pathlib.Path = path.joinpath("config.toml")
    visited = set()

    while config_path.exists():
        resolved = config_path.resolve()
        if resolved in visited:
            raise ValueError(
                f"Config redirect loop: {config_path} was already visited."
            )
        visited.add(resolved)

        # TOML files are UTF-8; "utf-8-sig" also skips a byte-order mark,
        # which Notepad and Windows PowerShell 5.1 can write.
        with open(config_path, encoding="utf-8-sig") as f:
            results = toml.load(f)

        try:
            redirect = results["redirect"]
        except KeyError:
            break

        # A relative redirect is relative to the file that contains it, not
        # to the directory PyMedPhys happened to be started from.
        config_path = config_path.parent.joinpath(redirect)

    return config_path


def get_config(path=None):
    with open(get_config_path(path), encoding="utf-8-sig") as f:
        return toml.load(f)


def _lock_path(path: pathlib.Path) -> pathlib.Path:
    target = path.resolve()
    return target.with_name(f".{target.name}.lock")


@contextlib.contextmanager
def config_for_update(*, per_user: bool = False):
    """Hold the writer locks from redirect selection through the caller's save.

    Pseudonymisation can replace the per-user redirect itself. Mosaiq
    follows it, so it must also coordinate with other users of the target.
    """
    root = get_config_dir() / "config.toml"
    root_lock = _lock_path(root)
    with contextlib.ExitStack() as locks:
        locks.enter_context(exclusive_lock(root_lock))
        source = get_config_path(root.parent)
        destination = root if per_user else source
        target_lock = _lock_path(destination)
        if target_lock != root_lock:
            locks.enter_context(exclusive_lock(target_lock))

        # Another writer may have updated the target while we waited.
        try:
            with open(source, encoding="utf-8-sig") as stream:
                config = toml.load(stream)
        except FileNotFoundError:
            config = {} if per_user else {"version": 0}
        yield destination, config


def save_config(path: pathlib.Path, config: dict) -> None:
    """Replace a configuration file only after writing all the UTF-8 text."""
    # Follow filesystem links as opening the original file for writing did.
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Replacing a directory entry alone would bypass a read-only file.
        with open(path, "r+", encoding="utf-8") as current:
            previous = os.fstat(current.fileno())
    except FileNotFoundError:
        previous = None

    if previous and previous.st_nlink > 1:
        raise ValueError("Cannot atomically update a config with multiple hard links.")

    descriptor, name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = pathlib.Path(name)
    try:
        with open(descriptor, "w", encoding="utf-8") as stream:
            toml.dump(config, stream)
            stream.flush()
            if previous is not None and os.name == "posix":
                _preserve_permissions(descriptor, previous)
            os.fsync(descriptor)

        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _preserve_permissions(descriptor: int, previous: os.stat_result) -> None:
    # A shared config must not transfer access to a different group.
    created = os.fstat(descriptor)
    if (created.st_uid, created.st_gid) != (previous.st_uid, previous.st_gid):
        os.fchown(descriptor, previous.st_uid, previous.st_gid)
    os.fchmod(descriptor, previous.st_mode & 0o777)
