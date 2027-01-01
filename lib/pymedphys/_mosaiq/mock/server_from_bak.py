# Copyright (C) 2026 Jeff (jdotc1)
# Copyright (C) 2024 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import json
import os
import pathlib
import re
import subprocess
import time

from pymedphys._imports import pymssql

DATA_DIR_IN_DOCKER_IMAGE = pathlib.Path("/mosaiq-data")
_MSSQL_IMAGE = "mcr.microsoft.com/mssql/server:2017-latest"


def _local_docker_command(endpoint):
    """Use one fixed local socket for all Docker operations."""
    local_unix_socket = endpoint.startswith("unix:///") and endpoint != "unix:///"
    local_windows_pipe = endpoint.startswith("npipe:////./pipe/") and (
        endpoint != "npipe:////./pipe/"
    )
    if not (local_unix_socket or local_windows_pipe):
        raise RuntimeError(
            "Mosaiq restoration requires a local Docker Engine "
            "(Unix socket or Windows named pipe); remote Docker hosts are unsupported."
        )
    return ["docker", "--host", endpoint]


def _docker_command():
    """Resolve and pin a local Docker endpoint before any daemon operations."""
    if os.environ.get("DOCKER_CONTEXT"):
        context = os.environ["DOCKER_CONTEXT"]
    elif os.environ.get("DOCKER_HOST"):
        return _local_docker_command(os.environ["DOCKER_HOST"])
    else:
        try:
            context = subprocess.check_output(
                ["docker", "context", "show"], text=True, stderr=subprocess.DEVNULL
            ).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise RuntimeError("Cannot determine the active Docker context.") from exc
        if not context:
            raise RuntimeError("Cannot determine the active Docker context.")

    try:
        endpoint = subprocess.check_output(
            [
                "docker",
                "context",
                "inspect",
                context,
                "--format",
                "{{.Endpoints.docker.Host}}",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(
            "Cannot verify the selected Docker endpoint; refusing to restore."
        ) from exc

    return _local_docker_command(endpoint)


def _pinned_docker_env():
    """Keep inherited Docker settings except competing endpoint selectors."""
    return {
        key: value
        for key, value in os.environ.items()
        if key not in {"DOCKER_CONTEXT", "DOCKER_HOST"}
    }


def _require_docker_engine_28_or_newer(docker_command):
    """Reject Engine versions with unsafe loopback port publishing."""
    try:
        version = subprocess.check_output(
            [*docker_command, "version", "--format", "{{.Server.Version}}"],
            env=_pinned_docker_env(),
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(
            "Cannot verify Docker Engine version. Docker Engine 28.0.0 or newer "
            "is required before restoring a Mosaiq database."
        ) from exc

    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:\+[0-9A-Za-z.-]+)?", version)
    if match is None or tuple(map(int, match.groups()[:3])) < (28, 0, 0):
        raise RuntimeError(
            f"Docker Engine version {version!r} is unsupported; "
            "Docker Engine 28.0.0 or newer is required for localhost-only "
            "Mosaiq database restoration."
        )


def _stop_previous_restore_containers(docker_command, bak_filepath):
    """Replace only recognised restore containers; never stop unrelated services."""
    try:
        container_ids = subprocess.check_output(
            [
                *docker_command,
                "ps",
                "--filter",
                "publish=1433/tcp",
                "--format",
                "{{.ID}}",
            ],
            env=_pinned_docker_env(),
            text=True,
            stderr=subprocess.DEVNULL,
        ).split()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Cannot check Docker containers using port 1433.") from exc

    for container_id in container_ids:
        try:
            inspected = subprocess.check_output(
                [*docker_command, "inspect", "--type", "container", container_id],
                env=_pinned_docker_env(),
                text=True,
                stderr=subprocess.DEVNULL,
            )
            (container,) = json.loads(inspected)
            bindings = container["NetworkSettings"]["Ports"].get("1433/tcp") or []
            if not any(binding["HostPort"] == "1433" for binding in bindings):
                continue
            matching_image = container["Config"]["Image"] == _MSSQL_IMAGE
            matching_mount = any(
                mount.get("Destination") == str(DATA_DIR_IN_DOCKER_IMAGE)
                and os.path.realpath(mount.get("Source", ""))
                == os.path.realpath(bak_filepath.parent)
                for mount in container["Mounts"]
            )
        except (
            OSError,
            subprocess.CalledProcessError,
            ValueError,
            TypeError,
            KeyError,
        ) as exc:
            raise RuntimeError(
                "Cannot verify the owner of Docker port 1433; refusing to restore."
            ) from exc

        if not (matching_image and matching_mount):
            raise RuntimeError(
                "Docker port 1433 is already published by an unrelated container; "
                "stop it manually before restoring a Mosaiq database."
            )
        # The pre-fix helper launched unnamed containers with this image and mount.
        # Stop but do not remove the old container or its stored patient data.
        try:
            subprocess.run(
                [*docker_command, "stop", container_id],
                env=_pinned_docker_env(),
                check=True,
                capture_output=True,
                text=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise RuntimeError(
                "Cannot stop the previous Mosaiq restore container; "
                "refusing to restore."
            ) from exc


def start_mssql_docker_image_with_bak_restore(
    bak_filepath: pathlib.Path, sa_password: str, database_name="PRACTICE"
):
    docker_command = _docker_command()
    _require_docker_engine_28_or_newer(docker_command)
    _stop_previous_restore_containers(docker_command, bak_filepath)
    volume_mount_string = f"{bak_filepath.parent}:{DATA_DIR_IN_DOCKER_IMAGE}"

    try:
        subprocess.run(
            [
                *docker_command,
                "run",
                "--platform",
                "linux/amd64",
                "-v",
                volume_mount_string,
                "-e",
                "ACCEPT_EULA=Y",
                "-e",
                "MSSQL_SA_PASSWORD",
                "-p",
                "127.0.0.1:1433:1433",
                "-d",
                _MSSQL_IMAGE,
            ],
            check=True,
            capture_output=True,
            text=True,
            env={**_pinned_docker_env(), "MSSQL_SA_PASSWORD": sa_password},
        )
    except (OSError, subprocess.CalledProcessError):
        # Do not display Docker output or the failed command.
        raise RuntimeError(
            "Cannot start the loopback-only Mosaiq SQL Server container; "
            "refusing to connect to an existing service on port 1433."
        ) from None

    for i in range(5):
        try:
            connection = pymssql.connect(
                "127.0.0.1",
                "sa",
                password=sa_password,
                port="1433",
                autocommit=True,
            )
        except pymssql.exceptions.OperationalError as e:
            if i == 4:
                raise

            print(e)

            time.sleep(5)
            continue

        break

    cursor = connection.cursor()

    bak_path_in_docker_image = DATA_DIR_IN_DOCKER_IMAGE / bak_filepath.name
    mdf_path = DATA_DIR_IN_DOCKER_IMAGE / "data.mdf"
    ldf_path = DATA_DIR_IN_DOCKER_IMAGE / "log.ldf"

    sql = f"""\
RESTORE DATABASE {database_name}
FROM DISK = '{bak_path_in_docker_image}'
WITH FILE = 1,
MOVE '{database_name}' TO '{mdf_path}',
MOVE '{database_name}_log' TO '{ldf_path}',
NOUNLOAD, REPLACE, STATS = 1\
"""

    cursor.execute(sql)
    connection.close()
