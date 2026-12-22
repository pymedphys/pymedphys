import functools
import getpass
import io
import json
import pathlib

from pymedphys._imports import keyring, requests

ZENODO_HOSTNAME = "zenodo.org"
BASE_URL = f"https://{ZENODO_HOSTNAME}/api/records/"
MAX_RECORD_METADATA_BYTES = 8 * 1024 * 1024
HERE = pathlib.Path(__file__).resolve().parent


@functools.lru_cache()
def get_zenodo_file_urls(record_name):
    files = get_all_zenodo_file_data(record_name)
    urls = {}
    for record in files:
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("key"), str)
            or record["key"] in urls
        ):
            raise ValueError("Unsafe Zenodo file path")
        urls[record["key"]] = record["links"]["self"]

    return urls


@functools.lru_cache()
def get_all_zenodo_file_data(record_name):
    record_id = get_zenodo_record_id(record_name)
    files = get_all_zenodo_file_data_by_id(record_id)

    return files


def _discard_redirect_body(response, **_kwargs):
    # Requests otherwise buffers redirect bodies even with stream=True.
    # Keep the redirect headers, but close the connection before it reads.
    if response.is_redirect:
        response.close()
        response.raw = io.BytesIO()


@functools.lru_cache()
def get_all_zenodo_file_data_by_id(record_id):
    # Stream and cap untrusted API metadata before decoding JSON. A 30-second
    # network timeout does not limit response size or JSON parsing memory.
    chunks = []
    total = 0
    with requests.get(
        f"{BASE_URL}{record_id}",
        timeout=30,
        stream=True,
        hooks={"response": _discard_redirect_body},
    ) as response:
        if response.status_code != 200:
            raise ValueError("HTTP error retrieving Zenodo metadata.")
        for chunk in response.iter_content(chunk_size=65536):
            total += len(chunk)
            if total > MAX_RECORD_METADATA_BYTES:
                raise ValueError("Zenodo metadata response exceeds the size limit")
            chunks.append(chunk)

    data = json.loads(b"".join(chunks))
    return data["files"]


@functools.lru_cache()
def get_zenodo_file_md5s(record_name):
    files = get_all_zenodo_file_data(record_name)
    checksums = {
        record["key"]: record["checksum"].replace("md5:", "") for record in files
    }

    return checksums


@functools.lru_cache()
def get_zenodo_record_id(record_name):
    with open(HERE.joinpath("zenodo.json")) as zenodo_file:
        zenodo = json.load(zenodo_file)

    try:
        record_id = zenodo[record_name]
    except KeyError:
        raise ValueError(
            "This Zenodo record isn't recorded within this version of PyMedPhys."
        )

    return record_id


def update_zenodo_record_id(record_name, record_id):
    with open(HERE.joinpath("zenodo.json")) as zenodo_file:
        zenodo = json.load(zenodo_file)

    zenodo[record_name] = record_id

    with open(HERE.joinpath("zenodo.json"), "w") as zenodo_file:
        json.dump(zenodo, zenodo_file, indent=2)


def get_zenodo_access_token(hostname=ZENODO_HOSTNAME):
    access_token = keyring.get_password("Zenodo", hostname)

    if access_token is None or access_token == "":
        print(
            "To upload files to Zenodo you need to provide a Zenodo "
            "access token. Please go to "
            f"https://{hostname}/account/settings/applications/tokens/new "
            "login to Zenodo and create a new access token.\n"
            "When creating the access token use the scopes `deposit:actions`, `deposit:write`, "
            "and `user:email`. Once you have your token copy it into the prompt below "
            "to continue with the upload."
        )
        access_token = getpass.getpass()
        set_zenodo_access_token(access_token, hostname)

    return access_token


def set_zenodo_access_token_cli(args):
    set_zenodo_access_token(args.token)


def set_zenodo_access_token(access_token, hostname=ZENODO_HOSTNAME):
    keyring.set_password("Zenodo", hostname, access_token)
