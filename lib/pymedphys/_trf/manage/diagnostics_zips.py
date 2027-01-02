# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import os
import pathlib
import re
import shutil
import unicodedata
import zipfile
from glob import escape, glob


def fetch_system_diagnostics(ip, storage_directory, other_directory=None):
    r"""Fetches and stores locally Linac system diagnostic files.

    For an Elekta Linac the system diagnostic backups are stored at
    \\IP\Backup\TCS\SDD+*.zip. These are copied to a defined local directory.

    Need to have logged in to this directory and ticked "remember credentials".
    You will need to use a login for the Linac NSS supplied by an Elekta
    engineer to access this file share.
    """

    backup_share_path = "\\\\{}\\Backup\\TCS\\".format(ip)
    diagnostic_file_search = "{}\\SDD+*.zip".format(backup_share_path)
    diagnostic_filepaths = glob(diagnostic_file_search)

    print("Found {} diagnostic zip files:".format(len(diagnostic_filepaths)))

    if other_directory is None:
        other_directory = storage_directory

    for nss_filepath in diagnostic_filepaths:
        basename = os.path.basename(nss_filepath)
        storage_filepath = os.path.join(storage_directory, basename)
        other_filepath = os.path.join(other_directory, basename)

        # lexists also detects dangling symlinks, which exists() misses.
        already_present = os.path.lexists(storage_filepath) or os.path.lexists(
            other_filepath
        )
        if already_present:
            print("    {} has already been copied.".format(basename))
            continue

        try:
            # Exclusive creation rejects a destination added after the check,
            # including a symlink aimed outside the diagnostic data directory.
            with (
                open(nss_filepath, "rb") as source,
                open(storage_filepath, "xb") as destination,
            ):
                shutil.copyfileobj(source, destination)
        except FileExistsError:
            print("    {} has already been copied.".format(basename))


def fetch_system_diagnostics_multi_linac(
    machine_ip_map,
    storage_directory,
    to_be_indexed="to_be_indexed",
    already_indexed="already_indexed",
):
    """Run `fetch_system_diagnostics` for a set of machines and corresponding
    IPs.

    Won't redownload the diagnostic files if that diagnostics zip filename
    exists in either to_be_indexed or already_indexed.

    Example
    -------

    machine_ip_map = {
        '2619': '10.0.0.1',
        '2694': '10.0.0.2'
    }

    storage_directory = 'path/to/diagnostics/storage'

    fetch_system_diagnostics_multi_linac(machine_ip_map, storage_directory)
    """

    for machine, ip in machine_ip_map.items():
        print("\nFetching diagnostic zip files from {} @ {}".format(machine, ip))
        machine_storage_directory = os.path.join(
            storage_directory, to_be_indexed, machine
        )
        already_indexed_directory = os.path.join(
            storage_directory, already_indexed, machine
        )

        pathlib.Path(machine_storage_directory).mkdir(parents=True, exist_ok=True)

        fetch_system_diagnostics(
            ip, machine_storage_directory, already_indexed_directory
        )

    print("")


def already_indexed_path(current_location, to_be_indexed, already_indexed):
    """Confine diagnostic archives to the corresponding incoming and archive trees.

    Both source and destination are resolved to reject parent components and
    symlinked directories that would otherwise escape the machine's storage.
    """
    incoming_root = pathlib.Path(to_be_indexed).resolve()
    archive = pathlib.Path(current_location)
    if archive.is_symlink():
        # shutil.move would move the link, not the file we validated.
        raise ValueError("Diagnostic ZIP must not be a symbolic link")
    source = archive.resolve()
    if not source.is_relative_to(incoming_root):
        raise ValueError("Diagnostic ZIP is outside the to-be-indexed directory")

    archived_root = pathlib.Path(already_indexed).resolve()
    output = archived_root / source.relative_to(incoming_root)
    destination = output.resolve()
    if not destination.is_relative_to(archived_root):
        raise ValueError(
            "Diagnostic ZIP destination is outside the already-indexed directory"
        )

    # shutil.move treats a directory as a request to append a filename.
    if output.is_symlink() or destination.is_dir():
        raise ValueError("Diagnostic ZIP destination must be a file path")
    # shutil.move would replace the earlier archive.
    if destination.exists():
        raise FileExistsError("A diagnostic ZIP with this name is already archived")

    return str(destination)


def _portable_member_part(part):
    """Reject components which zipfile or the host might silently rewrite."""
    if not part or part.endswith((" ", ".")):
        return False
    if any(c in '<>:"\\|?*' or ord(c) < 32 for c in part):
        return False
    stem = part.partition(".")[0].rstrip(" ").upper()
    return not re.fullmatch(
        r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", stem
    )


def _check_member(member, root):
    # Check the original spelling before asking the OS to resolve anything.
    # ZipInfo normalises backslashes on Windows and truncates at a NUL.
    parts = member.filename.split("/")
    if member.orig_filename != member.filename or not all(
        _portable_member_part(part) for part in parts
    ):
        raise ValueError("Unsafe diagnostic ZIP member path")

    target = root.joinpath(*parts)
    try:
        if not target.resolve().is_relative_to(root) or target.is_symlink():
            raise ValueError("Unsafe diagnostic ZIP member path")
        if target.exists() and (not target.is_file() or target.stat().st_nlink > 1):
            raise ValueError("Unsafe diagnostic ZIP member path")
    except (OSError, RuntimeError):
        raise ValueError("Unsafe diagnostic ZIP member path") from None


def _check_members_are_distinct(members):
    """Reject members that would share a file or need a file as a folder.

    Names that differ only in case share a file on Windows and macOS. Names
    that differ only in how Unicode composes them share one on macOS.
    """
    names = [unicodedata.normalize("NFC", member.filename) for member in members]
    paths = [
        tuple(unicodedata.normalize("NFC", name.casefold()).split("/"))
        for name in names
    ]
    files = set(paths)
    folders = {path[:length] for path in paths for length in range(1, len(path))}
    if len(files) != len(paths) or files & folders:
        raise ValueError("Conflicting diagnostic ZIP member paths")


def _is_already_extracted(zip_file, member, root):
    """Whether the same logfile is waiting, refusing a different one."""
    target = root.joinpath(*member.filename.split("/"))
    if not target.exists():
        return False
    if target.read_bytes() != zip_file.read(member):
        raise FileExistsError("A different logfile is already waiting to be indexed")
    return True


def extract_diagnostic_zips_and_archive(logfile_data_directory):
    diagnostics_directory = os.path.join(logfile_data_directory, "diagnostics")
    diagnostics_to_be_indexed = os.path.join(diagnostics_directory, "to_be_indexed")
    diagnostics_already_indexed = os.path.join(diagnostics_directory, "already_indexed")

    logfiles_to_be_indexed = os.path.join(logfile_data_directory, "to_be_indexed")

    diagnostics_search_string = os.path.join(
        escape(diagnostics_to_be_indexed), "*", "*.zip"
    )

    diagnostics_filepaths = glob(diagnostics_search_string)

    print(
        "There are {} diagnostic zips which need to be extracted".format(
            len(diagnostics_filepaths)
        )
    )

    for diagnostic_filepath in diagnostics_filepaths:
        if not pathlib.Path(diagnostic_filepath).is_file():
            raise ValueError("Diagnostic ZIP must be a regular file")
        path_to_be_moved_to = already_indexed_path(
            diagnostic_filepath, diagnostics_to_be_indexed, diagnostics_already_indexed
        )

        pathlib.Path(os.path.dirname(path_to_be_moved_to)).mkdir(
            parents=True, exist_ok=True
        )

        print("    Extracting {}".format(diagnostic_filepath))

        with zipfile.ZipFile(diagnostic_filepath, "r") as zip_file:
            members = [
                item for item in zip_file.infolist() if item.filename.endswith(".trf")
            ]
            root = pathlib.Path(logfiles_to_be_indexed).resolve()

            # Inspect every chosen member before extracting any: zipfile
            # normalises traversal names, but it follows existing symlinked
            # directories in the extraction destination.
            for member in members:
                _check_member(member, root)
            _check_members_are_distinct(members)
            members = [
                member
                for member in members
                if not _is_already_extracted(zip_file, member, root)
            ]

            for member in members:
                zip_file.extract(member, root)

        shutil.move(diagnostic_filepath, path_to_be_moved_to)
