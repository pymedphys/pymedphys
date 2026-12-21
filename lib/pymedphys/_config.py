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

    return _config_chain(pathlib.Path(path) / "config.toml")[-1]


def _config_chain(config_path: pathlib.Path) -> list[pathlib.Path]:
    """Include every redirect and the final path, even if it does not exist."""
    chain = [config_path]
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
        chain.append(config_path)

    return chain


def get_config(path=None):
    with open(get_config_path(path), encoding="utf-8-sig") as f:
        return toml.load(f)


def _lock_path(path: pathlib.Path) -> pathlib.Path:
    target = path.resolve()
    return target.with_name(f".{target.name}.lock")


@contextlib.contextmanager
def config_for_update(*, per_user: bool = False):
    """Keep the selected configuration reachable through the caller's save.

    A Mosaiq save through A -> B -> C must lock B as well as A and C.
    Otherwise a pseudonymisation save rooted at B can replace B's redirect
    with a copy of C that lacks the new site. Pseudonymisation writes only
    its own root and needs only read access to the source it copies.
    """
    root = get_config_dir() / "config.toml"
    while True:
        paths = [root] if per_user else _config_chain(root)
        lock_paths = {_lock_path(path) for path in paths}
        with contextlib.ExitStack() as locks:
            # Acquire exclusive locks in the same order for every writer.
            for lock_path in sorted(lock_paths):
                locks.enter_context(exclusive_lock(lock_path))

            # A redirect may have changed while we waited. Start again
            # without holding any locks if the new chain needs another one.
            chain = _config_chain(root)
            if not per_user and any(_lock_path(p) not in lock_paths for p in chain):
                continue

            source = chain[-1]
            try:
                with open(source, encoding="utf-8-sig") as stream:
                    config = toml.load(stream)
            except FileNotFoundError:
                config = {} if per_user else {"version": 0}
            destination = root if per_user else source
            yield destination, config
            return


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
