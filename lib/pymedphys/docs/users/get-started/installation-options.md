# Installation options

This page explains what the different ways of installing PyMedPhys give you.
For almost everyone, the answer is `pymedphys[user]`.

The 0.42 development branch supports Python 3.12, 3.13, and 3.14.
The latest documentation can describe changes ahead of the stable
release on PyPI. Check your installed version and its Python requirements
before following the migration examples.

## Recommended approach

For most users, we recommend using `uv` to manage Python and the virtual
environment, then installing PyMedPhys into that environment.

A minimal recommended flow is:

```bash
uv python install 3.12
uv venv --python 3.12
uv pip install "pymedphys[user]"
```

If you cannot install `uv` on your workstation, use the fallback path in the
[Quick Start Guide](quick-start.rst).

## macOS with Python 3.14

Installs that include `user` also include watchdog. Watchdog 6.0.0 has no macOS wheel
for Python 3.14, so building its FSEvents extension needs a C compiler and the
macOS SDK. If your installer needs to build watchdog, install
[Apple's Command Line Tools](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools):

```bash
xcode-select --install
```

Complete the installer, then check that both the compiler and SDK are available:

```bash
xcrun --find clang
xcrun --show-sdk-path
```

Both commands should print a path. If Xcode or its Command Line Tools are
already installed, run these checks before installing PyMedPhys.

## Why there is more than one install

A plain `pymedphys` install keeps the core package small.
Most features need optional packages, so PyMedPhys offers **extras**: named
sets of optional packages, requested in square brackets, as in
`"pymedphys[user]"`.

## What happens when a package is missing

PyMedPhys loads an optional package only when you use a feature that needs it.
So `import pymedphys` works on any install, and so does every feature whose
packages you have installed.

If you use a feature that needs a package you do not have, PyMedPhys stops with
an error that names the package and the command that installs it, for example:

```text
ModuleNotFoundError: PyMedPhys could not import "numpy" (needed for "numpy.inf"). It is provided by "numpy", which is in the optional "user" extra. Install the extra with:

    python -m pip install "pymedphys[user]==0.42.0"
```

Run that command in the same environment, then restart Python, your notebook
kernel, or `pymedphys gui`. The command keeps your installed version of
PyMedPhys and adds the missing packages. For most features the message
suggests the `user` extra. If you
manage the environment with `uv`, run the same requirement with
`uv pip install` instead of `python -m pip install`.

If you installed a development version from a source checkout, the message
instead suggests `python -m pip install -e ".[user]"`, to run in that checkout.

For how this works inside PyMedPhys, see
[Lazy imports and optional dependencies](../../contrib/info/lazy-imports.md).

## Important note about the commands on this page

The example commands below assume you already created a virtual environment,
such as the `.venv` made in the Quick Start Guide.

The extras examples below use `uv pip install`.
If you are using the fallback Python + `venv` + `pip` path, replace
`uv pip install` with `python -m pip install`.

Use quotes around the requirement string.
They help on shells that would otherwise interpret square brackets.

## Extras

| Extra | Install command | What it adds |
| --- | --- | --- |
| none | `uv pip install pymedphys` | Only the core package. Most features stop with an error that says what to install. |
| `user` | `uv pip install "pymedphys[user]"` | The main library, command-line tools, plotting helpers, and GUI. **Recommended for most people.** |
| `ai` | `uv pip install "pymedphys[user,ai]"` | The experimental Mosaiq AI chat app in the GUI. It sends questions and query results to Anthropic's API. |
| `text-detection` | `uv pip install "pymedphys[user,text-detection]"` | The experimental detector for burned-in text. It downloads a model on first use and needs ONNX Runtime, which has no wheel on Intel macOS. |
| `tests` | `uv pip install "pymedphys[tests]"` | `user`, `text-detection` where available, and the tools to run the test suite with `pymedphys dev tests`, for example to check an installation. |
| `all` | `uv pip install "pymedphys[all]"` | `user`, `ai`, and `tests` together. |

### Smaller installs for one feature

If you use only one part of PyMedPhys, for example on a server that only
receives DICOM files, a feature extra installs just what that feature needs.
Combine them with commas, for example `"pymedphys[gamma,dicom]"` for gamma on
DICOM files.

| Extra | Covers |
| --- | --- |
| `gamma` | `pymedphys.gamma`, `pymedphys.gamma_pass_counts`, and `pymedphys.gamma_percent_passed`. |
| `dicom` | `pymedphys.dicom` and the `pymedphys dicom` commands, including `listen` and `send`. |
| `mosaiq` | `pymedphys.mosaiq` and `pymedphys.Delivery.from_mosaiq`. |
| `icom` | `pymedphys icom listen` and `pymedphys.Delivery.from_icom`. |
| `trf` | `pymedphys.trf.read`, `pymedphys.Delivery.from_trf`, and the `pymedphys trf to-csv` and `detect` commands. Identifying TRF files against Mosaiq, with `pymedphys.trf.identify` or `pymedphys trf orchestrate`, needs `"pymedphys[trf,mosaiq]"`. |
| `cli` | The same as `user`, because the command line spans every feature. |

Use `user` for the GUI and plotting helpers such as
`pymedphys.metersetmap.display`, which needs Matplotlib. The smaller
feature extras omit those dependencies.

Before this release, the `dicom`, `icom`, and `mosaiq` extras did not include
everything their features needed: for example, `dicom` had no NumPy, which
DICOM anonymisation uses. They now do, and CI checks each extra on its own.
`mosaiq` no longer installs the packages that only TRF identification uses, so
install `"pymedphys[trf,mosaiq]"` for that.

## What most people should choose

Choose `user`. It suits workstation use, scripts and scheduled jobs, DICOM and
Mosaiq automation, iCOM services, and the GUI.

Choose a feature extra only when a smaller install matters, such as a
dedicated DICOM or iCOM service, and you use only that feature.

Add `ai` only if you want to try the experimental AI chat app, and `tests` only
if you want to run the test suite against your installation.

If you are contributing to PyMedPhys itself, follow the
[Contributors Guide](https://docs.pymedphys.com/en/latest/contrib/index.html)
instead. A source checkout uses dependency groups, which are not published to
PyPI, and `uv sync` installs everything a contributor needs.

## Conda environments

PyMedPhys's [conda-forge feedstock](https://github.com/conda-forge/pymedphys-feedstock)
is archived. Its last release is 0.11.0 (2019), and it will not receive updates.
Install current releases from PyPI with pip inside your conda environment.

Use a dedicated environment with a supported Python version and pip. Choose
an unused environment name, such as `pymedphys-pip` in this example:

```bash
conda create --name pymedphys-pip python=3.12 pip
conda activate pymedphys-pip
python -m pip install --upgrade "pymedphys[user]"
```

If you installed PyMedPhys from conda-forge, use a new environment for the
PyPI installation. This keeps the old conda-managed installation separate.
You can use an existing environment if its Python version is supported by
the current PyPI release and it has pip and no conda-forge PyMedPhys packages:
activate it and run the `python -m pip` command above.

Check the installed version in that environment:

```bash
python -c "import pymedphys; print(pymedphys.__version__)"
```

It should report the current PyPI release, rather than 0.11.0. For more on
mixing the package managers, see
[Conda's guidance on pip](https://docs.conda.io/projects/conda/en/stable/user-guide/tasks/manage-environments.html#using-pip-in-an-environment).

## Next step

Once you know which install you want, continue to the
[Quick Start Guide](quick-start.rst).

If you are still deciding how you want to use PyMedPhys, read
[Choose your path](choose-your-path.md).
