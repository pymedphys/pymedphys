# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Derek Lane

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Entering Mosaiq connection details when no site is configured.

The credential store and the database are replaced with in-memory fakes,
so these tests cover the setup flow and the config it saves, not live
Mosaiq connectivity.
"""

# pylint: disable = redefined-outer-name, import-outside-toplevel

import functools
import os
import pathlib
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Iterator, List, Tuple

from pymedphys._imports import pytest
from pymedphys._imports import toml

from pymedphys import _config as pmp_config

from . import apptest_utilities as utl

pytest.importorskip("streamlit")

HOSTNAME = "mosaiq.example.test"
OTHER_HOSTNAME = "other.example.test"
UNREACHABLE_HOSTNAME = "typo.example.test"


def _connection_app():
    import streamlit as st

    from pymedphys._streamlit.utilities import mosaiq as st_mosaiq

    connection = st_mosaiq.get_mosaiq_connection_with_prompts()
    st.write(f"Connected: `{connection}`")
    st.text_input("Patient ID")


@pytest.fixture
def config_dir(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[pathlib.Path]:
    from pymedphys._imports import streamlit as st

    directory = tmp_path / ".pymedphys"
    directory.mkdir()
    monkeypatch.setattr(pmp_config, "config_dir_path", lambda: directory)

    st.cache_data.clear()
    st.cache_resource.clear()
    yield directory
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture
def connections() -> List[str]:
    """The connections the fake database has opened, in order."""
    return []


@pytest.fixture
def credential_store(
    monkeypatch: pytest.MonkeyPatch, connections: List[str]
) -> Dict[Tuple, Dict[str, str]]:
    """Stand in for the keyring and accept any stored username and password.

    Connecting to ``UNREACHABLE_HOSTNAME`` fails, as for a mistyped server.
    """
    from pymedphys._mosaiq import connect as _connect
    from pymedphys._mosaiq import credentials as _credentials

    store: Dict[Tuple, Dict[str, str]] = {}

    def get_username_and_password(hostname, port, database):
        entry = store.get((hostname, port, database), {})
        return entry.get("username"), entry.get("password")

    def save(field):
        def save_field(value, hostname, port, database):
            store.setdefault((hostname, port, database), {})[field] = value

        return save_field

    def connect_with_credentials(username, _password, hostname, port, database):
        if hostname == UNREACHABLE_HOSTNAME:
            raise ConnectionError(f"Unable to connect to {hostname}")
        connection = f"{username}@{hostname}:{port}/{database}"
        connections.append(connection)
        return connection

    monkeypatch.setattr(
        _credentials,
        "get_username_and_password_without_prompt_fallback",
        get_username_and_password,
    )
    monkeypatch.setattr(_credentials, "save_username", save("username"))
    monkeypatch.setattr(_credentials, "save_password", save("password"))
    monkeypatch.setattr(_connect, "connect_with_credentials", connect_with_credentials)

    return store


def _start():
    from streamlit.testing.v1 import AppTest

    return AppTest.from_function(
        _connection_app, default_timeout=utl.INDEX_TIMEOUT_SECONDS
    ).run()


def _submit(app_test, *, save: bool, hostname: str = HOSTNAME):
    utl.widget(app_test.text_input, "SQL Server Hostname").input(hostname).run()
    utl.widget(app_test.checkbox, "Save connection details to config file").set_value(
        save
    ).run()
    app_test.button(key="mosaiq_prompt_connect").click().run()
    utl.assert_no_exception(app_test)


def _store_credentials(credential_store, hostname=HOSTNAME):
    credential_store[(hostname, 1433, "MOSAIQ")] = {
        "username": "physicist",
        "password": "secret",
    }


def _log_in(app_test, username="physicist", password="secret"):
    utl.widget(app_test.text_input, _username_label(app_test)).input(username).run()
    utl.widget(app_test.text_input, "Password").input(password).run()
    [login] = [b for b in app_test.button if b.key != "mosaiq_prompt_connect"]
    login.click().run()
    utl.assert_no_exception(app_test)


def _username_label(app_test):
    [label] = [w.label for w in app_test.text_input if w.label.startswith("Username")]
    return label


# Python's default on Western European versions of Windows, unless its UTF-8 mode
# is on, whatever the platform; a call that names an encoding overrides it.
_open_in_cp1252 = functools.partial(open, encoding="cp1252")


def _saved_sites(config_dir):
    path = config_dir / "config.toml"
    if not path.exists():
        return []
    return toml.loads(path.read_text(encoding="utf-8")).get("site", [])


def _assert_no_exception_besides_cached_widget_warning(app_test):
    """The login form for a configured site is drawn inside the
    ``st.cache_resource`` function ``get_cached_mosaiq_connection``, so
    Streamlit warns about widgets in a cached function."""
    exceptions = [
        e.value for e in app_test.exception if "in a cached function" not in e.value
    ]
    assert not exceptions, f"The app raised: {exceptions}"


def _connected(app_test):
    return utl.code_values(app_test, "Connected")


def _labels(elements):
    return [element.label for element in elements]


@pytest.mark.usefixtures("credential_store")
def test_unsaved_connection_survives_credential_and_patient_entry(config_dir):
    app_test = _start()
    _submit(app_test, save=False)

    username = [w for w in app_test.text_input if w.label.startswith("Username")]
    assert len(username) == 1
    username[0].input("physicist").run()
    utl.widget(app_test.text_input, "Password").input("secret").run()
    [login] = [b for b in app_test.button if b.key != "mosaiq_prompt_connect"]
    login.click().run()
    utl.assert_no_exception(app_test)

    expected = f"physicist@{HOSTNAME}:1433/MOSAIQ"
    assert _connected(app_test) == [expected]

    utl.widget(app_test.text_input, "Patient ID").input("989898").run()
    utl.assert_no_exception(app_test)

    assert _connected(app_test) == [expected]
    assert utl.widget(app_test.text_input, "Patient ID").value == "989898"
    assert not (config_dir / "config.toml").exists()


@pytest.mark.usefixtures("config_dir")
def test_changing_a_submitted_setting_needs_another_connect(credential_store):
    credential_store[(HOSTNAME, 1433, "MOSAIQ")] = {
        "username": "physicist",
        "password": "secret",
    }
    app_test = _start()
    _submit(app_test, save=False)
    assert len(_connected(app_test)) == 1

    utl.widget(app_test.text_input, "SQL Server Hostname").input(
        "other.example.test"
    ).run()
    utl.assert_no_exception(app_test)

    assert _connected(app_test) == []
    assert "Patient ID" not in _labels(app_test.text_input)


def test_saved_site_replaces_the_setup_form(config_dir, credential_store):
    """A config that loads but has no Mosaiq site is cached before saving."""
    (config_dir / "config.toml").write_text("version = 0\n", encoding="utf-8")
    credential_store[(HOSTNAME, 1433, "MOSAIQ")] = {
        "username": "physicist",
        "password": "secret",
    }
    app_test = _start()
    _submit(app_test, save=True)

    utl.widget(app_test.text_input, "Patient ID").input("989898").run()
    utl.assert_no_exception(app_test)

    assert "SQL Server Hostname" not in _labels(app_test.text_input)
    assert utl.widget(app_test.text_input, "Patient ID").value == "989898"
    assert len(_connected(app_test)) == 1


@pytest.mark.parametrize("hops", [1, 2])
def test_saving_writes_to_the_file_config_is_read_from(config_dir, hops):
    from pymedphys._streamlit.utilities import mosaiq as st_mosaiq

    target = config_dir / "shared" / "config.toml"
    target.parent.mkdir()
    target.write_text("version = 0\n", encoding="utf-8")

    source = target
    for hop in range(hops - 1):
        source = config_dir / f"hop{hop}.toml"
        source.write_text(f"redirect = '{target}'\n", encoding="utf-8")
    root = config_dir / "config.toml"
    root.write_text(f"redirect = '{source}'\n", encoding="utf-8")

    saved_to = st_mosaiq.save_mosaiq_config_to_file("clinic", HOSTNAME)

    assert saved_to == target
    assert toml.loads(root.read_text(encoding="utf-8")) == {"redirect": str(source)}
    [site] = pmp_config.get_config()["site"]
    assert site["name"] == "clinic"
    assert site["mosaiq"]["hostname"] == HOSTNAME


def test_saving_keeps_the_config_utf8(config_dir, monkeypatch):
    """TOML files are UTF-8, whatever the platform's default encoding."""
    from pymedphys._streamlit.utilities import mosaiq as st_mosaiq

    monkeypatch.setattr(pmp_config, "open", _open_in_cp1252, raising=False)

    root = config_dir / "config.toml"
    target = config_dir / "José.toml"
    root.write_text("redirect = 'José.toml'\n", encoding="utf-8-sig")
    target.write_text("version = 0\n\n[[site]]\nname = 'Ávila'\n", encoding="utf-8-sig")

    assert st_mosaiq.save_mosaiq_config_to_file("Hôpital", HOSTNAME) == target

    assert not target.read_text(encoding="utf-8").startswith("\ufeff")
    assert [site["name"] for site in pmp_config.get_config()["site"]] == [
        "Ávila",
        "Hôpital",
    ]


def test_failed_endpoint_is_not_saved_and_can_be_corrected(
    config_dir, credential_store
):
    _store_credentials(credential_store, UNREACHABLE_HOSTNAME)
    app_test = _start()
    utl.widget(app_test.text_input, "SQL Server Hostname").input(
        UNREACHABLE_HOSTNAME
    ).run()
    app_test.button(key="mosaiq_prompt_connect").click().run()

    assert app_test.exception
    assert _saved_sites(config_dir) == []
    assert "SQL Server Hostname" in _labels(app_test.text_input)

    _submit(app_test, save=True)
    _log_in(app_test)

    assert _connected(app_test) == [f"physicist@{HOSTNAME}:1433/MOSAIQ"]
    [site] = _saved_sites(config_dir)
    assert site["mosaiq"]["hostname"] == HOSTNAME


@pytest.mark.usefixtures("credential_store")
def test_site_is_saved_only_after_first_login(config_dir):
    app_test = _start()
    _submit(app_test, save=True)

    assert _username_label(app_test)
    assert _saved_sites(config_dir) == []

    _log_in(app_test)

    expected = f"physicist@{HOSTNAME}:1433/MOSAIQ"
    assert _connected(app_test) == [expected]
    [site] = _saved_sites(config_dir)
    assert site["name"] == "my-site"

    # The next rerun connects through the saved site, using the stored login.
    utl.widget(app_test.text_input, "Patient ID").input("989898").run()
    utl.assert_no_exception(app_test)

    assert "SQL Server Hostname" not in _labels(app_test.text_input)
    assert _connected(app_test) == [expected]


@pytest.mark.usefixtures("config_dir")
def test_connection_is_reused_across_reruns(credential_store, connections):
    _store_credentials(credential_store)
    app_test = _start()
    _submit(app_test, save=False)

    for patient_id in ["989898", "123456", "555555"]:
        utl.widget(app_test.text_input, "Patient ID").input(patient_id).run()
        utl.assert_no_exception(app_test)

    assert connections == [f"physicist@{HOSTNAME}:1433/MOSAIQ"]


@pytest.mark.usefixtures("config_dir")
def test_changing_the_endpoint_opens_a_new_connection(credential_store, connections):
    _store_credentials(credential_store)
    _store_credentials(credential_store, OTHER_HOSTNAME)
    app_test = _start()
    _submit(app_test, save=False)
    _submit(app_test, save=False, hostname=OTHER_HOSTNAME)

    expected = f"physicist@{OTHER_HOSTNAME}:1433/MOSAIQ"
    assert _connected(app_test) == [expected]
    assert connections == [f"physicist@{HOSTNAME}:1433/MOSAIQ", expected]


def test_configured_sites_keep_separate_logins(config_dir, credential_store):
    """Two sites with the same alias still get their own login."""
    sites = "".join(
        f"""
[[site]]
name = "{name}"

[site.mosaiq]
hostname = "{hostname}"
alias = "Clinic Mosaiq"
"""
        for name, hostname in [("north", HOSTNAME), ("south", OTHER_HOSTNAME)]
    )
    (config_dir / "config.toml").write_text(f"version = 0\n{sites}", encoding="utf-8")

    app_test = _start()
    assert _username_label(app_test) == (
        f"Username for the SQL server on Clinic Mosaiq ({HOSTNAME}:1433/MOSAIQ)"
    )
    utl.widget(app_test.text_input, _username_label(app_test)).input("north-user").run()

    utl.widget(app_test.radio, "Site").set_value("south").run()
    _assert_no_exception_besides_cached_widget_warning(app_test)

    assert _username_label(app_test) == (
        f"Username for the SQL server on Clinic Mosaiq ({OTHER_HOSTNAME}:1433/MOSAIQ)"
    )
    assert utl.widget(app_test.text_input, _username_label(app_test)).value == ""
    assert credential_store[(HOSTNAME, 1433, "MOSAIQ")] == {"username": "north-user"}
    assert (OTHER_HOSTNAME, 1433, "MOSAIQ") not in credential_store


def test_configured_sql_connection_is_not_shared_between_sessions(
    config_dir, credential_store, connections
):
    (config_dir / "config.toml").write_text(
        'version = 0\n[[site]]\nname = "test"\n[site.mosaiq]\nhostname = "'
        + HOSTNAME
        + '"\n',
        encoding="utf-8",
    )
    _store_credentials(credential_store)

    first_session = _start()
    second_session = _start()
    utl.assert_no_exception(first_session)
    utl.assert_no_exception(second_session)

    expected = f"physicist@{HOSTNAME}:1433/MOSAIQ"
    assert _connected(first_session) == [expected]
    assert _connected(second_session) == [expected]
    assert connections == [expected, expected]

    utl.widget(first_session.text_input, "Patient ID").input("SYNTHETIC").run()
    utl.assert_no_exception(first_session)
    assert _connected(first_session) == [expected]
    assert connections == [expected, expected]


def test_failed_replace_keeps_previous_config(config_dir, monkeypatch):
    from pymedphys._streamlit.utilities import mosaiq as st_mosaiq

    target = config_dir / "shared" / "settings.toml"
    target.parent.mkdir()
    original = b"version = 0\n"
    target.write_bytes(original)
    (config_dir / "config.toml").write_text(
        "redirect = 'shared/settings.toml'\n", encoding="utf-8"
    )

    def fail_replace(source, destination):
        assert pathlib.Path(source).parent == target.parent
        assert destination == target
        assert target.read_bytes() == original
        update = toml.loads(pathlib.Path(source).read_text(encoding="utf-8"))
        assert update["site"][0]["name"] == "Ávila"
        raise PermissionError("replacement failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        with pytest.raises(PermissionError, match="replacement failed"):
            st_mosaiq.save_mosaiq_config_to_file("Ávila", HOSTNAME)

    assert target.read_bytes() == original
    assert not list(target.parent.glob("*.tmp"))
    assert st_mosaiq.save_mosaiq_config_to_file("Ávila", HOSTNAME) == target
    assert pmp_config.get_config()["site"][0]["name"] == "Ávila"


def _overlap_saves(monkeypatch, save_first, save_second):
    """Hold the first complete file just before replacement while a second writer starts."""
    replace = os.replace
    ready = threading.Event()
    release = threading.Event()
    started = threading.Event()

    def pause_first(source, destination):
        if not ready.is_set():
            ready.set()
            assert release.wait(timeout=10)
        replace(source, destination)

    def start_second():
        started.set()
        return save_second()

    monkeypatch.setattr(os, "replace", pause_first)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(save_first)
        try:
            assert ready.wait(timeout=10)
            second = pool.submit(start_second)
            assert started.wait(timeout=10)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.5)
        finally:
            release.set()
        return first.result(timeout=10), second.result(timeout=10)


def test_concurrent_sites_share_a_redirect_target(config_dir, monkeypatch):
    from pymedphys._streamlit.utilities.mosaiq import save_mosaiq_config_to_file

    # Two config roots under one account redirect to the same file.
    user = threading.local()
    monkeypatch.setattr(pmp_config, "config_dir_path", lambda: user.directory)
    target = config_dir / "sites.toml"
    target.write_text("version = 1\n", encoding="utf-8")

    def save(site):
        user.directory = config_dir / site
        user.directory.mkdir()
        (user.directory / "config.toml").write_text(
            "redirect = '../sites.toml'\n", encoding="utf-8"
        )
        return save_mosaiq_config_to_file(site, HOSTNAME)

    _overlap_saves(monkeypatch, lambda: save("Ávila"), lambda: save("Hôpital"))
    settings = toml.loads(target.read_text(encoding="utf-8"))
    assert settings["version"] == 1
    assert [site["name"] for site in settings["site"]] == ["Ávila", "Hôpital"]


@pytest.mark.parametrize("site_first", [True, False])
@pytest.mark.parametrize("intermediate", [False, True], ids=["same-root", "chained"])
def test_site_and_pseudonymisation_saves_share_a_lock(
    config_dir, monkeypatch, site_first, intermediate
):
    from pymedphys._experimental.pseudonymisation import strategy
    from pymedphys._streamlit.utilities.mosaiq import save_mosaiq_config_to_file

    # A follows B to C. A first-time pseudonymisation save can replace
    # B's redirect while Mosaiq is writing the site to C.
    user = threading.local()
    monkeypatch.setattr(pmp_config, "config_dir_path", lambda: user.directory)
    pseudo_dir = config_dir
    if intermediate:
        pseudo_dir = config_dir / "B"
        pseudo_dir.mkdir()
        (config_dir / "config.toml").write_text(
            "redirect = 'B/config.toml'\n", encoding="utf-8-sig"
        )

    target = pseudo_dir / "shared.toml"
    target.write_text("version = 1\n", encoding="utf-8")
    (pseudo_dir / "config.toml").write_text(
        "redirect = 'shared.toml'\n", encoding="utf-8"
    )

    def save_site():
        user.directory = config_dir
        return save_mosaiq_config_to_file("Ávila", HOSTNAME)

    def save_offset():
        user.directory = pseudo_dir
        return get_jitter()

    get_jitter = strategy._get_epoch_jitter  # pylint: disable=protected-access
    get_jitter.cache_clear()
    try:
        if site_first:
            path, jitter = _overlap_saves(monkeypatch, save_site, save_offset)
            assert path == target
        else:
            jitter, path = _overlap_saves(monkeypatch, save_offset, save_site)
            assert path == pseudo_dir / "config.toml"
            assert target.read_text(encoding="utf-8") == "version = 1\n"
    finally:
        get_jitter.cache_clear()

    assert pmp_config.get_config_path(config_dir) == pseudo_dir / "config.toml"
    config = pmp_config.get_config(config_dir)
    assert config["version"] == 1
    assert config["pseudo"]["epoch_jitter"] == jitter
    assert config["site"][0]["name"] == "Ávila"


def test_editing_a_site_preserves_other_settings(config_dir):
    from pymedphys._streamlit.utilities.mosaiq import save_mosaiq_config_to_file

    path = config_dir / "config.toml"
    path.write_text(
        "[[site]]\nname = 'Ávila'\n[site.mosaiq]\nhostname = 'old'\ntimeout = 10\n",
        encoding="utf-8",
    )
    save_mosaiq_config_to_file("Ávila", HOSTNAME, port=1434, database="test")

    [site] = pmp_config.get_config()["site"]
    assert site["name"] == "Ávila"
    assert site["mosaiq"] == {
        "hostname": HOSTNAME,
        "port": 1434,
        "alias": "Ávila Mosaiq SQL Server",
        "database": "test",
        "timeout": 10,
    }
