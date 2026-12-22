"""External Pinnacle image IDs and DICOM files cannot escape patient input."""

import logging
from types import SimpleNamespace

import pytest

from pymedphys._pinnacle import pinnacle_image


def _image(root, image_id):
    parent = SimpleNamespace(logger=logging.getLogger("pinnacle-image-security"))
    return pinnacle_image.PinnacleImage(
        parent, str(root), {"ImageSetID": image_id}
    )


@pytest.mark.parametrize(
    "image_id",
    ["", "../outside", "nested/../../outside", r"..\outside", "C:outside", "bad\x00id"],
)
@pytest.mark.parametrize("property_name", ["image_info", "image_header", "image_set"])
def test_pinnacle_image_properties_reject_untrusted_ids(
    tmp_path, image_id, property_name
):
    image = _image(tmp_path, image_id)
    with pytest.raises(ValueError, match="Unsafe Pinnacle image set identifier"):
        getattr(image, property_name)


def test_pinnacle_image_input_alias_is_not_followed(tmp_path):
    parent = tmp_path / "selected"
    parent.mkdir()
    unrelated = tmp_path / "other-patient"
    unrelated.write_text("private", encoding="utf-8")
    try:
        (parent / "ImageSet_7.ImageInfo").symlink_to(unrelated)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable")

    with pytest.raises(ValueError, match="Unsafe Pinnacle image set path"):
        _image(parent, "7").image_info


def test_pinnacle_image_normal_names_are_preserved(tmp_path):
    image = _image(tmp_path, 7)
    assert image._image_set_path(".ImageInfo") == str(
        tmp_path / "ImageSet_7.ImageInfo"
    )
    assert image._image_set_path(".DICOM") == str(
        tmp_path / "ImageSet_7.DICOM"
    )
