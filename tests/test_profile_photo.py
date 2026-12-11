"""Profile photos: upload, processing (crop, resize, metadata removed), removal and who may see them."""
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from apps.accounts.models import ProfilePhoto, UserRole

from .conftest import make_user


def image_file(fmt="JPEG", size=(800, 600), name="me.jpg", exif_gps=False):
    img = Image.new("RGB", size, (200, 80, 30))
    buf = io.BytesIO()
    kwargs = {}
    if exif_gps:
        exif = Image.Exif()
        exif[0x8825] = {2: (0, 19, 0), 4: (32, 35, 0)}  # GPS block with a latitude and longitude
        exif[0x010F] = "PhoneMaker"
        kwargs["exif"] = exif
    img.save(buf, format=fmt, **kwargs)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f"image/{fmt.lower()}")


def upload(client, f):
    return client.post(reverse("accounts:profile_photo"), {"action": "upload", "photo": f})


@pytest.mark.django_db
def test_upload_stores_square_jpeg_without_metadata(client_for):
    user = make_user("Pia Photo", UserRole.PARTICIPANT)
    r = upload(client_for(user), image_file(exif_gps=True))
    assert r.status_code == 302
    user.refresh_from_db()
    assert user.photo_updated_at is not None
    stored = Image.open(io.BytesIO(bytes(ProfilePhoto.objects.get(user=user).image)))
    assert stored.format == "JPEG" and stored.size == (320, 320)
    assert len(stored.getexif()) == 0, "camera and location metadata must be removed"


@pytest.mark.django_db
def test_png_with_transparency_is_accepted(client_for):
    user = make_user(None, UserRole.PARTICIPANT)
    img = Image.new("RGBA", (300, 500), (0, 0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    r = upload(client_for(user), SimpleUploadedFile("a.png", buf.getvalue(), content_type="image/png"))
    assert r.status_code == 302 and ProfilePhoto.objects.filter(user=user).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("payload, name", [
    (b"this is not an image", "notes.jpg"),
    (b"GIF89a" + b"\x00" * 50, "anim.gif"),
])
def test_bad_files_are_rejected_with_a_message(client_for, payload, name):
    user = make_user(None, UserRole.PARTICIPANT)
    r = upload(client_for(user), SimpleUploadedFile(name, payload, content_type="image/jpeg"))
    assert r.status_code == 422
    assert b'class="error-text"' in r.content
    user.refresh_from_db()
    assert user.photo_updated_at is None and not ProfilePhoto.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_gif_is_rejected(client_for):
    user = make_user(None, UserRole.PARTICIPANT)
    r = upload(client_for(user), image_file(fmt="GIF", name="a.gif"))
    assert r.status_code == 422 and b"JPEG, PNG or WebP" in r.content


@pytest.mark.django_db
def test_too_large_file_is_rejected(client_for, settings):
    settings.PROFILE_PHOTO_MAX_BYTES = 1000
    user = make_user(None, UserRole.PARTICIPANT)
    r = upload(client_for(user), image_file(size=(1200, 1200)))
    assert r.status_code == 422 and b"too large" in r.content


@pytest.mark.django_db
def test_missing_file_is_rejected(client_for):
    user = make_user(None, UserRole.PARTICIPANT)
    r = client_for(user).post(reverse("accounts:profile_photo"), {"action": "upload"})
    assert r.status_code == 422 and b"Choose a photo" in r.content


@pytest.mark.django_db
def test_remove_photo(client_for):
    user = make_user(None, UserRole.PARTICIPANT)
    c = client_for(user)
    upload(c, image_file())
    r = c.post(reverse("accounts:profile_photo"), {"action": "remove"})
    assert r.status_code == 302
    user.refresh_from_db()
    assert user.photo_updated_at is None and not ProfilePhoto.objects.filter(user=user).exists()
    assert c.get(reverse("accounts:photo", args=[user.pk])).status_code == 404


@pytest.mark.django_db
def test_upload_requires_sign_in(client):
    r = client.post(reverse("accounts:profile_photo"), {"action": "upload", "photo": image_file()})
    assert r.status_code == 302 and "/accounts/login/" in r["Location"]


@pytest.mark.django_db
def test_who_can_see_a_photo(client_for, enrol, lead, outsider, admin):
    me = enrol("Brenda Member")
    classmate = enrol("Collins Classmate")
    stranger = make_user("Sam Stranger", UserRole.PARTICIPANT)
    upload(client_for(me.participant_user), image_file())
    url = reverse("accounts:photo", args=[me.participant_user.pk])

    for viewer in (me.participant_user, classmate.participant_user, lead, admin):
        r = client_for(viewer).get(url)
        assert r.status_code == 200, viewer
        assert r["Content-Type"] == "image/jpeg"
        assert "no-store" in r["Cache-Control"]
    for viewer in (stranger, outsider):  # outsider: approved facilitator, not assigned to this cohort
        assert client_for(viewer).get(url).status_code == 404, viewer


@pytest.mark.django_db
def test_photo_shows_in_sidebar_and_roster(client_for, enrol, lead, cohort):
    e = enrol("Diana Shown")
    upload(client_for(e.participant_user), image_file())
    photo_url = reverse("accounts:photo", args=[e.participant_user.pk])
    assert photo_url in client_for(e.participant_user).get(reverse("accounts:profile")).content.decode()
    assert photo_url in client_for(lead).get(reverse("facilitator:cohort", args=[cohort.pk])).content.decode()
