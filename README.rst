|logo|

.. |logo| image:: https://github.com/pymedphys/pymedphys/raw/ca501275227f190a77e641a75af925d9070952b6/lib/pymedphys/docs/_static/pymedphys_title.svg
    :target: https://docs.pymedphys.com/

.. START_OF_DOCS_IMPORT

**A community effort to develop an open standard library for Medical Physics
in Python. We build high quality, transparent software together via peer review
and open source distribution. Open code is better science.**

|build| |pypi| |python| `Licences and notices`_

.. |build| image:: https://github.com/pymedphys/pymedphys/actions/workflows/ci.yml/badge.svg?branch=main
   :target: https://github.com/pymedphys/pymedphys/actions/workflows/ci.yml

.. |pypi| image:: https://img.shields.io/pypi/v/pymedphys
    :target: https://pypi.org/project/pymedphys/

.. |python| image:: https://img.shields.io/pypi/pyversions/pymedphys
    :target: https://pypi.org/project/pymedphys/

What is PyMedPhys?
==================

PyMedPhys is an open-source Medical Physics Python library built by an open
community that values code sharing, review, improvement, and learning from each
other. It is inspired by the collaborative work of our physics peers in
astronomy and the `Astropy Project`_. PyMedPhys is available on `PyPI`_ and
`GitHub`_.

PyMedPhys supports three main ways of working:

* a Python library for notebooks, scripts, and clinic-specific tooling
* a command line interface (CLI) for repeatable automation
* a point-and-click app layer for selected workflows

Beta level of development
*************************

PyMedPhys is in beta. Minor releases can change public interfaces. From
``0.42.0``, the `gamma stability policy`_ covers the documented options,
result attributes, and point-counting rules. The `gamma migration guide`_
shows how to update scripts written for ``0.41.0``. The `Release Notes`_
flag changes to numerical results and identify calculations to repeat.

Start here
**********

If you are new to PyMedPhys, start with these four questions in order:

1. `What PyMedPhys can do`_
2. `Choose your path`_
3. `Installation options`_
4. `Quick Start Guide`_

Common task areas
*****************

PyMedPhys is often used to:

* compare dose or fluence-like data with gamma, interpolation, and MetersetMap
* work with DICOM and pseudonymisation workflows
* work with delivery, logfile, and iCom data
* query or integrate with Mosaiq
* use point-and-click apps for selected workflows

Install PyMedPhys
*****************

PyMedPhys currently supports Python 3.12, 3.13, and 3.14.

For most users, we recommend using ``uv`` to create an environment and install
PyMedPhys:

.. code:: bash

    uv python install 3.12
    uv venv --python 3.12
    uv pip install "pymedphys[user]"

If you cannot use ``uv`` on your workstation, the `Quick Start Guide`_ also
includes a standard Python + ``venv`` + ``pip`` fallback path.

Choose the right interface
**************************

Use the **Python library** when you want notebooks, analysis, plots, and
clinic-specific workflows.

Use the **CLI** when you want repeatable commands, scheduled jobs, or shell
automation.

Use the **app layer** when you want the least coding and a graphical workflow.

For a fuller comparison, read `Choose your path`_.

Documentation
=============

The PyMedPhys documentation has two overarching guides:

1. **The Users Guide**: where you can `get started`_ with the library, the CLI,
   and the app layer; read task-focused `how-to guides`_; find
   `background information`_ on larger projects and concepts; and browse the
   `Technical Reference`_ when you already know the feature you need.

2. **The Contributors Guide**: for those who want to contribute to PyMedPhys.
   This includes the `Contributors Guide`_ landing page, detailed
   `workstation setup guides`_, important `repository information`_, and some
   `tips & tricks`_ for common problems.

Community
*********

PyMedPhys has a
`GitHub Discussions <https://github.com/pymedphys/pymedphys/discussions>`_
page to help users find their feet and to support collaboration and general
discussion.

.. END_OF_DOCS_IMPORT

Citing PyMedPhys
================

PyMedPhys' first paper in the Journal of Open Source Software contains more
background information, including the `Statement of Need`_. You can access the
paper `here <https://joss.theoj.org/papers/10.21105/joss.04555>`_.

When referencing PyMedPhys, please cite this paper as follows:

*Biggs, S., Jennings, M., Swerdloff, S., Chlap, P., Lane, D., Rembish, J.,
McAloney, J., King, P., Ayala, R., Guan, F., Lambri, N., Crewson, C.,
Sobolewski, M. (2022). PyMedPhys: A community effort to develop an open,
Python-based standard library for medical physics applications. Journal of Open
Source Software, 7(78), 4555, https://doi.org/10.21105/joss.04555*

Development
===========

PyMedPhys uses `uv`_ for package and project management and Hatchling to build
distributions. See the `Contributors Guide`_ for the complete setup and PR
workflow.

After cloning the repository, install the PyMedPhys dependencies and set up
pre-commit by running:

.. code:: bash

    uv sync --python 3.14 --locked
    uv run -- pre-commit install

Run automated tests with:

.. code:: bash

    uv run -- pymedphys dev tests


.. START_OF_TEAM

Our Team
========

PyMedPhys is built and supported by its maintainers and contributors, past and
present.

Maintainers
***********

* `Matthew Jennings`_
    * `Icon Oncology Group`_, UK

.. _`Matthew Jennings`: https://github.com/Matthew-Jennings

* `Simon Biggs`_ (founder)
    * `Anthropic PBC`_

.. _`Simon Biggs`: https://github.com/SimonBiggs

* `Phillip Chlap`_
    * `Radformation Inc.`_, USA
    * `University of New South Wales`_, Australia

.. _`Phillip Chlap`: https://github.com/pchlap

* `Stuart Swerdloff`_
    * `SJS Targeted Solutions, LLP`_, New Zealand

.. _`Stuart Swerdloff`: https://github.com/sjswerdloff


|sjs|

Recent contributors
********************

Recent contributions include code, review, testing, documentation, and user
support.

* `Jeffrey D. Cooney <https://github.com/jdotc1>`_

* `Cody Crewson`_
    * `Saskatchewan Cancer Agency`_, Canada

.. _`Cody Crewson`: https://github.com/crcrewso

* `Derek Lane`_ (`DLaneAtElekta`_)
    * `ELEKTA AB`_, Houston TX

.. _`Derek Lane`: https://github.com/dg1an3
.. _`DLaneAtElekta`: https://github.com/DLaneAtElekta

* `Chen-Yang Su <https://github.com/chenyangsu>`_

* `Marchant Van der Walt <https://github.com/kkushsyndrome-stack>`_

* `Vishu`_
    * `Hansraj College`_, India

.. _`Vishu`: https://github.com/httpsVishu

* `Matthew Ward <https://github.com/MattAWard>`_

* `Guopei Zhu`_
    * Shanghai Ninth People's Hospital, China

.. _`Guopei Zhu`: https://github.com/antica1

Contributor acknowledgements
****************************

* `Rafael Ayala <https://github.com/ayalalazaro>`_ (QuickCheck tools and tests)
* `Cedric Belanger <https://github.com/cedricbelanger>`_ (RT Dose pixel spacing)
* `David Buckle <https://github.com/db72-git>`_ (plan complexity tools)
* `Matthew Cooper <https://github.com/matthewdeancooper>`_ (auto-contouring)
* `Marcus Fisk`_ (Streamlit and iCOM)
    * `Cancer Care Riverina`_, Australia

.. _`Marcus Fisk`: https://github.com/laser47-hue

* `Fada Guan`_ (gamma examples)
    * `Yale University School of Medicine`_, USA

.. _`Fada Guan`: https://github.com/guanfada

* `Marcelo Jordao`_ (TRF decoding)
    * `ELEKTA AB`_, Hong Kong SAR

.. _`Marcelo Jordao`: https://github.com/mguerrajordao

* `Paul King <https://github.com/kingrpaul>`_ (sinograms and profiles)
* `Nicola Lambri`_ (gamma tutorials and development tooling)
    * `IRCCS Humanitas Research Hospital`_, Italy
    * `Humanitas University`_, Italy

.. _`Nicola Lambri`: https://github.com/nlambriICH

* `Pedro Martinez <https://github.com/peterg1t>`_ (linac QA tools for
  graticules, jaws, and light and radiation field alignment, plus Oncentra
  brachytherapy utilities)
* `Jacob McAloney <https://github.com/JacobMcAloney>`_ (film comparison)
* `mfizyczka <https://github.com/mfizyczka>`_ (TRF test data and format investigation)
* `Jake Rembish`_ (plan transfer, weekly chart checks, plan scoring, and the
  JOSS paper)

  * `UT Health San Antonio`_, USA

.. _`Jake Rembish`: https://github.com/rembishj

* `Matthew Sobolewski <https://github.com/msobolewski>`_ (early Winston–Lutz
  development)
* `Milo Vermeulen <https://github.com/mivermeu>`_ (package path handling)
* `Philip Yarra <https://github.com/PhilipYarra>`_ (Pinnacle export)

|uth| |ccr|

See the `GitHub contributor history`_ for more contributors.

.. _`GitHub contributor history`: https://github.com/pymedphys/pymedphys/graphs/contributors

..
   Unfortunately :target: being a variable name is no longer supported by
   GitHub within README.rst files. So... unfortunately we have some duplication
   below.

.. |uth| image:: https://github.com/pymedphys/pymedphys/raw/3f8d82fc3b53eb636a75336477734e39fa406110/docs/logos/UTHSA_logo.png
    :target: https://www.uthscsa.edu/academics/biomedical-sciences/programs/radiological-sciences-phd

.. |sjs| image:: https://github.com/pymedphys/pymedphys/raw/7e9204656e0468b0843533472553a03a99387386/logos/swerdloff.png
    :target: https://github.com/sjswerdloff

.. |ccr| image:: https://github.com/pymedphys/pymedphys/raw/ec61e4e63a8624f4df44a8e90931bd0bca748e20/logos/cancercareriverina_200x200.png
    :target: https://cancercare.com.au/clinics/cancer-care-riverina/

.. _`Anthropic PBC`: https://www.anthropic.com/

.. _`ELEKTA AB`: https://www.elekta.com/

.. _`Icon Oncology Group`: https://icongroup.global/en/our-services/cancer-services-united-kingdom/

.. _`University of New South Wales`: https://www.unsw.edu.au/

.. _`UT Health San Antonio`: https://www.uthscsa.edu/academics/biomedical-sciences/programs/radiological-sciences-phd

.. _`SJS Targeted Solutions, LLP`: https://github.com/sjswerdloff

.. _`Radformation Inc.`: https://radformation.com/

.. _`IRCCS Humanitas Research Hospital`: https://www.humanitas.net/

.. _`Saskatchewan Cancer Agency`: http://www.saskcancer.ca/

.. _`Humanitas University`: https://www.hunimed.eu/

.. _`Yale University School of Medicine`: https://medicine.yale.edu/

.. _`Cancer Care Riverina`: https://cancercare.com.au/clinics/cancer-care-riverina/

.. _`Hansraj College`: https://hansrajcollege.ac.in/

.. END_OF_TEAM

Third-party content
*******************

PyMedPhys's own code is licensed under Apache-2.0. The distributions also
include MIT-licensed code, the TCIA Private Tag Dictionary under CC-BY-3.0,
and LOINC content under its own licence. The `package metadata`_ lists the
combined licence expression and the licence and notice files shipped with
the package.

PyMedPhys's DICOM de-identification includes tables generated from the DICOM
Standard, edition 2026e, and rule files that name its attributes and codes:

* DICOM PS3.3 2026e, © NEMA
* DICOM PS3.4 2026e, © NEMA
* DICOM PS3.6 2026e, © NEMA
* DICOM PS3.15 2026e, © NEMA
* DICOM PS3.16 2026e, © NEMA

The National Electrical Manufacturers Association (NEMA) publishes the DICOM
Standard at https://www.dicomstandard.org/. The tables were extracted
automatically from the published DICOM Standard and may contain errors. The
published Standard is authoritative. PyMedPhys regenerates the tables for each
new edition of the DICOM Standard.

DICOM® is the registered trademark of the National Electrical Manufacturers
Association (NEMA) for its standards publications relating to digital
communications of medical information. NEMA does not endorse, sponsor, or
certify PyMedPhys.

Some of PyMedPhys's data tables include LOINC codes, which carry this notice:

This material contains content from LOINC (http://loinc.org). LOINC is
copyright © Regenstrief Institute, Inc. and the Logical Observation
Identifiers Names and Codes (LOINC) Committee and is available at no cost
under the license at http://loinc.org/license. LOINC® is a registered United
States trademark of Regenstrief Institute, Inc.

.. _`Astropy Project`: https://www.astropy.org/
.. _`PyPI`: https://pypi.org/project/pymedphys/
.. _`GitHub`: https://github.com/pymedphys/pymedphys

.. _`Release Notes`: https://github.com/pymedphys/pymedphys/blob/main/CHANGELOG.md
.. _`gamma stability policy`: https://docs.pymedphys.com/en/latest/users/ref/lib/gamma.html#what-is-stable
.. _`gamma migration guide`: https://docs.pymedphys.com/en/latest/users/ref/lib/gamma.html#moving-from-versions-before-0-42-0
.. _`Licences and notices`: https://github.com/pymedphys/pymedphys#third-party-content
.. _`package metadata`: https://github.com/pymedphys/pymedphys/blob/main/pyproject.toml

.. _`Statement of Need`: https://docs.pymedphys.com/en/latest/statement-of-need.html
.. _`What PyMedPhys can do`: https://docs.pymedphys.com/en/latest/users/get-started/what-pymedphys-can-do.html
.. _`Choose your path`: https://docs.pymedphys.com/en/latest/users/get-started/choose-your-path.html
.. _`Installation options`: https://docs.pymedphys.com/en/latest/users/get-started/installation-options.html
.. _`Quick Start Guide`: https://docs.pymedphys.com/en/latest/users/get-started/quick-start.html
.. _`get started`: https://docs.pymedphys.com/en/latest/users/get-started/index.html
.. _`how-to guides`: https://docs.pymedphys.com/en/latest/users/howto/index.html
.. _`background information`: https://docs.pymedphys.com/en/latest/users/background/index.html
.. _`Technical Reference`: https://docs.pymedphys.com/en/latest/users/ref/index.html
.. _`Contributors Guide`: https://docs.pymedphys.com/en/latest/contrib/index.html
.. _`workstation setup guides`: https://docs.pymedphys.com/en/latest/contrib/setups/index.html
.. _`repository information`: https://docs.pymedphys.com/en/latest/contrib/info/index.html
.. _`tips & tricks`: https://docs.pymedphys.com/en/latest/contrib/tips/index.html
.. _`uv`: https://docs.astral.sh/uv/
