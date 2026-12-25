"""Identity (FR01–FR04): registration, contact verification, roles and facilitator approval."""
import hashlib
import io
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.errors import Forbidden, ValidationFailed
from apps.core.ratelimit import check_rate

from .models import (
    PHONE_RE,
    ContactVerification,
    FacilitatorProfile,
    ParticipantProfile,
    ProfilePhoto,
    User,
    UserRole,
    normalize_email,
    normalize_phone,
)

logger = logging.getLogger("ctt.accounts")
VERIFY_TTL = timedelta(hours=24)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@transaction.atomic
def register_participant(*, full_name: str, email: str | None, phone: str | None, password: str,
                         date_of_birth=None, gender=None, district=None) -> User:
    """Public registration grants the participant role only — never facilitator approval or admin."""
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email

    errors = {}
    full_name = (full_name or "").strip()
    email = normalize_email(email)
    phone = normalize_phone(phone)
    if not full_name:
        errors["full_name"] = "Enter your name."
    if not email and not phone:
        errors["email"] = "Enter an email address or a phone number."
    if email:
        try:
            validate_email(email)
        except ValidationError:
            errors["email"] = "Enter a valid email address."
        else:
            if User.objects.filter(email__iexact=email).exists():
                errors["email"] = "An account already uses this email. Sign in or recover your password."
    if phone:
        if not PHONE_RE.match(phone):
            errors["phone"] = "Enter a phone number like 0772 123456 or +256772123456."
        elif User.objects.filter(phone_e164=phone).exists():
            errors["phone"] = "An account already uses this phone number."
    try:
        validate_password(password or "", User(full_name=full_name, email=email))
    except ValidationError as exc:
        errors["password"] = " ".join(exc.messages)
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", fields=errors)
    try:
        user = User.objects.create_user(full_name=full_name, email=email, phone_e164=phone, password=password)
    except IntegrityError:
        # A concurrent registration with the same contact won the race.
        raise ValidationFailed("An account already uses this contact.", fields={"email": "Already registered."})
    ParticipantProfile.objects.create(user=user, date_of_birth=date_of_birth or None, gender=gender or None, district=district)
    return user


def phone_verification_available() -> bool:
    return bool(settings.PHONE_OTP_BACKEND)


def start_verification(user: User, channel: str, request=None) -> None:
    """Send a single-use token. Only its digest is stored. Tokens are never logged."""
    if channel == "phone" and not phone_verification_available():
        logger.info("verification_unavailable user=%s channel=phone", user.pk)
        return
    check_rate("verify_send", f"{channel}:{user.pk}")
    if channel == "email" and user.email:
        token = secrets.token_urlsafe(32)
        ContactVerification.objects.create(
            user=user, channel="email", contact_value=user.email, token_digest=_digest(token), expires_at=timezone.now() + VERIFY_TTL
        )
        path = reverse("accounts:verify_email", args=[token])
        link = request.build_absolute_uri(path) if request else path
        try:
            send_mail(
                "Confirm your email for Called to Thrive",
                f"Hello {user.full_name},\n\nConfirm your email address by opening this link within 24 hours:\n{link}\n\n"
                "If you did not create this account you can ignore this message.",
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
            )
        except Exception:  # the account still exists; the person can ask for a new link from the verify page
            logger.exception("verification_send_failed user=%s channel=email", user.pk)
            return
        logger.info("verification_sent user=%s channel=email", user.pk)
    elif channel == "phone" and user.phone_e164:
        # Only the newest code works, so asking for more codes does not make guessing easier.
        ContactVerification.objects.filter(user=user, channel="phone", used_at__isnull=True).update(used_at=timezone.now())
        code = f"{secrets.randbelow(10**6):06d}"
        ContactVerification.objects.create(
            user=user, channel="phone", contact_value=user.phone_e164, token_digest=_digest(f"{user.pk}:{code}"),
            expires_at=timezone.now() + timedelta(minutes=15),
        )
        send_phone_code(user.phone_e164, code)
        logger.info("verification_sent user=%s channel=phone", user.pk)


def send_phone_code(phone: str, code: str) -> None:
    """D10: phone OTP needs an approved SMS provider. Until one is chosen, development prints to the console
    (like Django's console email backend). Production refuses rather than silently failing."""
    if settings.PHONE_OTP_BACKEND == "console":
        print(f"[phone-otp console backend] code for {phone[:4]}…{phone[-2:]}: {code}")  # noqa: T201 - dev only
        return
    raise RuntimeError("No SMS provider is configured for phone verification.")


def pending_email_verification(token: str) -> User | None:
    """Whose confirmation link this is, if it still works. Changes nothing."""
    v = ContactVerification.objects.filter(token_digest=_digest(token), channel="email").select_related("user").first()
    if v is None or v.used_at or v.expires_at <= timezone.now() or (v.user.email or "").lower() != v.contact_value.lower():
        return None
    return v.user if v.user.is_active else None


@transaction.atomic
def claim_account(token: str, password: str, confirm: str) -> User | None:
    """The owner of the inbox did not choose this account's password: replace it, then confirm the email.

    Someone else may have signed up with their address. Changing the password signs that person out everywhere."""
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    user = pending_email_verification(token)
    if user is None:
        return None
    try:
        validate_password(password or "", user)
    except ValidationError as exc:
        raise ValidationFailed("Please correct the highlighted fields.", fields={"new_password": " ".join(exc.messages)}) from None
    if password != confirm:
        raise ValidationFailed("Please correct the highlighted fields.", fields={"confirm_password": "The two passwords do not match."})
    user = verify_email_token(token)
    if user is None:
        return None
    user.set_password(password)
    user.save(update_fields=["password", "updated_at"])
    logger.info("account_claimed user=%s", user.pk)
    return user


@transaction.atomic
def verify_email_token(token: str) -> User | None:
    v = ContactVerification.objects.select_for_update().filter(token_digest=_digest(token), channel="email").select_related("user").first()
    if v is None or v.used_at or v.expires_at <= timezone.now():
        return None
    user = v.user
    if (user.email or "").lower() != v.contact_value.lower():
        return None  # contact changed since the token was issued
    v.used_at = timezone.now()
    v.save(update_fields=["used_at"])
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email_verified_at"])
    return user


def verify_phone_code(user: User, code: str) -> bool:
    check_rate("verify_phone_code", str(user.pk))  # outside the transaction, so a wrong guess is always counted
    return _verify_phone_code(user, code)


@transaction.atomic
def _verify_phone_code(user: User, code: str) -> bool:
    v = ContactVerification.objects.select_for_update().filter(
        user=user, channel="phone", token_digest=_digest(f"{user.pk}:{(code or '').strip()}")
    ).first()
    if v is None or v.used_at or v.expires_at <= timezone.now() or v.contact_value != user.phone_e164:
        return False
    v.used_at = timezone.now()
    v.save(update_fields=["used_at"])
    user.phone_verified_at = timezone.now()
    user.save(update_fields=["phone_verified_at"])
    return True


@transaction.atomic
def apply_as_facilitator(user: User, note: str = "") -> FacilitatorProfile:
    """Adds the facilitator role with a pending profile. Pending facilitators cannot operate cohorts (FR03)."""
    UserRole.objects.get_or_create(user=user, role=UserRole.FACILITATOR)
    profile, created = FacilitatorProfile.objects.get_or_create(user=user, defaults={"application_note": (note or "").strip()})
    if not created and profile.approval_status == FacilitatorProfile.REJECTED:
        profile.approval_status = FacilitatorProfile.PENDING
        profile.application_note = (note or "").strip()
        profile.save(update_fields=["approval_status", "application_note", "updated_at"])
    user._role_cache = None
    return profile


@transaction.atomic
def set_facilitator_status(admin: User, profile: FacilitatorProfile, status: str) -> FacilitatorProfile:
    if not admin.is_admin:
        raise Forbidden("Only administrators approve facilitators.")
    if status not in {FacilitatorProfile.APPROVED, FacilitatorProfile.REJECTED, FacilitatorProfile.SUSPENDED, FacilitatorProfile.PENDING}:
        raise ValidationFailed("Unknown status.")
    profile.approval_status = status
    if status == FacilitatorProfile.APPROVED:
        profile.approved_by = admin
        profile.approved_at = timezone.now()
    profile.save()
    logger.info("facilitator_status user=%s status=%s by=%s", profile.user_id, status, admin.pk)
    return profile


@transaction.atomic
def set_affiliation(admin: User, partner, facilitator: User, active: bool):
    from apps.programme.models import PartnerFacilitator

    if not admin.is_admin:
        raise Forbidden("Only administrators manage affiliations.")
    if not facilitator.has_role(UserRole.FACILITATOR):
        raise ValidationFailed("That account has not applied as a facilitator.")
    if not active:
        from apps.cohorts.models import CohortFacilitator
        from apps.cohorts.services import open_cohorts_led_by

        leading = list(open_cohorts_led_by(facilitator, partner))
        if leading:
            names = ", ".join(c.name for c in leading)
            raise ValidationFailed(
                f"{facilitator.full_name} leads {names}. Assign a new lead there before unlinking them from {partner.name}."
            )
        # Their assistant roles in this partner's cohorts end with the link.
        CohortFacilitator.objects.filter(
            cohort__partner=partner, facilitator_user=facilitator, assignment_role="assistant", ended_at__isnull=True
        ).update(ended_at=timezone.now())
    affiliation, _ = PartnerFacilitator.objects.get_or_create(partner=partner, facilitator_user=facilitator)
    affiliation.status = "active" if active else "inactive"
    affiliation.save()
    return affiliation


@transaction.atomic
def grant_admin(admin: User, user: User) -> None:
    if not admin.is_admin:
        raise Forbidden("Only administrators can grant the admin role.")
    UserRole.objects.get_or_create(user=user, role=UserRole.ADMIN)
    logger.info("role_granted user=%s role=admin by=%s", user.pk, admin.pk)


# ---------------------------------------------------------------------------
# Profile photos
# ---------------------------------------------------------------------------
PHOTO_FORMATS = {"JPEG", "PNG", "WEBP"}
PHOTO_MAX_PIXELS = 40_000_000  # refuse "decompression bomb" images that are tiny files but huge in memory


def process_photo(upload) -> bytes:
    """Validate an uploaded image and return a square JPEG of PROFILE_PHOTO_SIZE pixels.

    The image is re-encoded from its pixels, so camera metadata (including GPS location) is never kept.
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    def bad(msg):
        return ValidationFailed(msg, {"photo": msg})

    if upload is None:
        raise bad("Choose a photo to upload.")
    if upload.size > settings.PROFILE_PHOTO_MAX_BYTES:
        raise bad(f"That photo is too large. Choose one under {settings.PROFILE_PHOTO_MAX_BYTES // (1024 * 1024)} MB.")
    try:
        data = upload.read()
        # Naming the formats keeps Pillow's many other, rarely used readers away from uploaded files.
        with Image.open(io.BytesIO(data), formats=tuple(PHOTO_FORMATS)) as probe:
            fmt = probe.format
            if fmt not in PHOTO_FORMATS:
                raise bad("Use a JPEG, PNG or WebP photo.")
            if probe.width * probe.height > PHOTO_MAX_PIXELS:
                raise bad("That photo is too large. Choose a smaller one.")
            probe.verify()
        with Image.open(io.BytesIO(data), formats=tuple(PHOTO_FORMATS)) as img:
            img = ImageOps.exif_transpose(img)  # respect the phone's rotation before metadata is dropped
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                img = Image.new("RGB", rgba.size, (255, 255, 255))
                img.paste(rgba, mask=rgba.split()[-1])
            else:
                img = img.convert("RGB")
            size = settings.PROFILE_PHOTO_SIZE
            img = ImageOps.fit(img, (size, size), method=Image.Resampling.LANCZOS)
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
            return out.getvalue()
    except ValidationFailed:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise bad("We couldn't read that file as a photo. Use a JPEG, PNG or WebP picture.") from None


@transaction.atomic
def set_profile_photo(user: User, upload) -> None:
    image = process_photo(upload)
    ProfilePhoto.objects.update_or_create(user=user, defaults={"image": image, "content_type": "image/jpeg"})
    user.photo_updated_at = timezone.now()
    user.save(update_fields=["photo_updated_at", "updated_at"])


@transaction.atomic
def remove_profile_photo(user: User) -> None:
    ProfilePhoto.objects.filter(user=user).delete()
    user.photo_updated_at = None
    user.save(update_fields=["photo_updated_at", "updated_at"])


def photo_versions(user_ids) -> dict[str, object]:
    """{user id as text: photo_updated_at} for the given users who have a photo — for the avatar_by_id tag."""
    return {
        str(pk): ts
        for pk, ts in User.objects.filter(pk__in=list(user_ids), photo_updated_at__isnull=False).values_list("pk", "photo_updated_at")
    }


# --------------------------------------------------------------------------- administrators


def configured_admin_emails() -> set[str]:
    return {normalize_email(e) for e in getattr(settings, "ADMIN_EMAILS", []) if e}


def apply_configured_admin(user: User) -> bool:
    """Give the admin role to an account whose email is listed in DJANGO_ADMIN_EMAILS.

    Only for a verified email address on an active account, so nobody can claim the role
    just by registering with that address: they would have to open its inbox first."""
    if not (user and user.email and user.email_verified_at and user.status == "active"):
        return False
    if normalize_email(user.email) not in configured_admin_emails() or user.is_admin:
        return False
    UserRole.objects.get_or_create(user=user, role=UserRole.ADMIN)
    user._role_cache = None
    logger.info("admin_granted user=%s by=DJANGO_ADMIN_EMAILS", user.pk)
    return True


@transaction.atomic
def grant_admin_by_email(actor: User, email: str) -> User:
    if not actor.is_admin:
        raise Forbidden("Only administrators can add administrators.")
    email = normalize_email(email)
    target = User.objects.filter(email__iexact=email).first() if email else None
    if target is None:
        raise ValidationFailed(
            "No account uses that email. Ask the person to sign up first, then add them.", fields={"email": "No account found."}
        )
    if target.status != "active":
        raise ValidationFailed("That account is not active.", fields={"email": "Account not active."})
    if not target.email_verified_at:
        raise ValidationFailed(
            "That person has not confirmed their email address yet. Ask them to open the confirmation email first.",
            fields={"email": "Email not confirmed yet."},
        )
    UserRole.objects.get_or_create(user=target, role=UserRole.ADMIN)
    target._role_cache = None
    logger.info("admin_granted user=%s by=%s", target.pk, actor.pk)
    return target


@transaction.atomic
def revoke_admin(actor: User, target: User) -> None:
    if not actor.is_admin:
        raise Forbidden("Only administrators can remove administrators.")
    if target.pk == actor.pk:
        raise ValidationFailed("You cannot remove your own administrator role. Ask another administrator.")
    if target.email and normalize_email(target.email) in configured_admin_emails():
        raise ValidationFailed(
            f"{target.full_name} is listed in DJANGO_ADMIN_EMAILS on the server, so they would get the role back at their next "
            "sign-in. Remove their email from that setting on Render first."
        )
    admins = UserRole.objects.select_for_update().filter(role=UserRole.ADMIN)
    if admins.count() <= 1:
        raise ValidationFailed("The programme must keep at least one administrator.")
    UserRole.objects.filter(user=target, role=UserRole.ADMIN).delete()
    logger.info("admin_revoked user=%s by=%s", target.pk, actor.pk)


# --------------------------------------------------------------------------- password help from an administrator
# Passwords are stored only as one-way hashes, so nobody, administrators included, can look one up.


def password_help_problem(actor: User, target: User) -> str | None:
    """Why this administrator cannot change this person's password, or None if they can."""
    if target.pk == actor.pk:
        return "This is your own account. Sign out and use “Forgot password?” to change your password."
    if target.is_admin:
        return "Administrators change their own passwords with “Forgot password?” on the sign-in page."
    if target.status != "active":
        return "That account is not active."
    return None


def _check_password_help(actor: User, target: User) -> None:
    if not actor.is_admin:
        raise Forbidden("Only administrators can help with passwords.")
    problem = password_help_problem(actor, target)
    if problem:
        raise ValidationFailed(problem)


def create_password_reset_link(actor: User, target: User, request) -> str:
    """A link the person opens to choose their own password. It stops working once used, or once they sign in."""
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    _check_password_help(actor, target)
    path = reverse("accounts:password_reset_confirm", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(target.pk)), "token": default_token_generator.make_token(target),
    })
    logger.info("password_reset_link_created user=%s by=%s", target.pk, actor.pk)
    return request.build_absolute_uri(path)


@transaction.atomic
def set_password_for(actor: User, target: User, password: str, confirm: str) -> None:
    """Replace someone's password. Django then signs them out everywhere, because sessions are tied to the hash."""
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    _check_password_help(actor, target)
    try:
        validate_password(password or "", target)
    except ValidationError as exc:
        raise ValidationFailed("Please correct the highlighted fields.", fields={"new_password": " ".join(exc.messages)}) from None
    if password != confirm:
        raise ValidationFailed("Please correct the highlighted fields.", fields={"confirm_password": "The two passwords do not match."})
    target.set_password(password)
    target.save(update_fields=["password", "updated_at"])
    logger.info("password_changed user=%s by=%s", target.pk, actor.pk)
