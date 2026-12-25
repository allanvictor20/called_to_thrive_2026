import logging

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from apps.core.errors import Throttled, ValidationFailed
from apps.core.ratelimit import check_rate, client_ip, refund_rate
from apps.core.utils import opt_date
from apps.programme.models import District

from . import services
from .models import FacilitatorProfile, ParticipantProfile, ProfilePhoto, User, normalize_email, normalize_phone

logger = logging.getLogger("ctt.accounts")


def _next_param(request) -> str:
    """The page to go to afterwards, or "" unless it is a page on this site. Never show or follow a raw ?next=."""
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return ""


def _safe_next(request, default="core:home"):
    return _next_param(request) or reverse_lazy(default)


def _contact_key(contact: str) -> str:
    """One name per account for rate limits, however the email or phone number is typed."""
    contact = (contact or "").strip()
    return f"contact:{(normalize_email(contact) if '@' in contact else normalize_phone(contact)) or ''}"


def register(request):
    if request.user.is_authenticated:
        return redirect("core:home")
    ctx = {"data": {}, "errors": {}, "districts": District.objects.select_related("region"), "next": _next_param(request)}
    if request.method == "POST":
        ctx["data"] = request.POST
        try:
            check_rate("register", client_ip(request))
            user = services.register_participant(
                full_name=request.POST.get("full_name"),
                email=request.POST.get("email"),
                phone=request.POST.get("phone"),
                password=request.POST.get("password"),
                date_of_birth=opt_date(request.POST.get("date_of_birth")),
                gender=request.POST.get("gender") or None,
                district=District.objects.filter(pk=request.POST.get("district")).first() if request.POST.get("district") else None,
            )
        except ValidationFailed as exc:
            # Field names only, never what was typed.
            logger.info("registration_rejected fields=%s", ",".join(sorted(exc.fields)) or "-")
            ctx["errors"] = exc.fields
            ctx["error_message"] = exc.message
            return render(request, "accounts/register.html", ctx, status=422)
        except Throttled as exc:
            ctx["error_message"] = exc.message
            return render(request, "accounts/register.html", ctx, status=429)
        login(request, user, backend="apps.accounts.backends.ContactBackend")
        services.start_verification(user, "email" if user.email else "phone", request)
        sent = user.email or services.phone_verification_available()
        messages.success(request, "Your account is ready. We sent you a verification message." if sent else "Your account is ready.")
        return redirect(f"{reverse_lazy('accounts:verify')}?next={_safe_next(request)}")
    return render(request, "accounts/register.html", ctx)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("core:home")
    ctx = {"contact": "", "next": _next_param(request)}
    if request.method == "POST":
        contact = (request.POST.get("contact") or "").strip()
        ctx["contact"] = contact
        ip, key = client_ip(request), _contact_key(contact)
        try:
            check_rate("login_ip", ip)
            check_rate("login", key)
        except Throttled as exc:
            ctx["error_message"] = exc.message
            return render(request, "accounts/login.html", ctx, status=429)
        user = authenticate(request, contact=contact, password=request.POST.get("password"))
        if user is None:
            ctx["error_message"] = "That contact and password do not match an active account."
            return render(request, "accounts/login.html", ctx, status=401)
        refund_rate("login_ip", ip)  # only failed attempts count
        refund_rate("login", key)
        login(request, user)  # rotates the session key
        if services.apply_configured_admin(user):
            messages.success(request, "You are now an administrator of Called to Thrive.")
        return redirect(_safe_next(request))
    return render(request, "accounts/login.html", ctx)


@require_POST
def logout_view(request):
    logout(request)
    return redirect("accounts:login")


@login_required
def verify(request):
    user = request.user
    ctx = {"next": _next_param(request), "phone_available": services.phone_verification_available()}
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "resend_email" and user.email:
                services.start_verification(user, "email", request)
                messages.info(request, "We sent a new link to your email.")
            elif action == "send_phone" and user.phone_e164 and ctx["phone_available"]:
                services.start_verification(user, "phone", request)
                messages.info(request, "We sent a code to your phone.")
            elif action == "check_phone" and ctx["phone_available"]:
                if services.verify_phone_code(user, request.POST.get("code", "")):
                    messages.success(request, "Your phone number is verified.")
                    return redirect(_safe_next(request))
                ctx["error_message"] = "That code is not valid or has expired."
        except Throttled as exc:
            ctx["error_message"] = exc.message
            return render(request, "accounts/verify.html", ctx, status=429)
        return render(request, "accounts/verify.html", ctx)
    return render(request, "accounts/verify.html", ctx)


def verify_email(request, token):
    """Confirm an email address, only for someone who holds both the link and the account's password.

    The link alone is not enough: a stranger could sign up with someone else's address and wait for the owner
    to click it. The owner of the inbox can instead choose a new password, which signs the stranger out."""
    user = services.pending_email_verification(token)
    if user is None:
        return render(request, "accounts/verify_failed.html", status=400)
    if request.user.pk != user.pk:
        ctx = {"person": user, "errors": {}}
        if request.method != "POST":
            return render(request, "accounts/confirm_email.html", ctx)
        try:
            if request.POST.get("action") == "claim":
                user = services.claim_account(token, request.POST.get("new_password", ""), request.POST.get("confirm_password", ""))
            else:
                key = _contact_key(user.email)
                check_rate("login", key)
                if not user.check_password(request.POST.get("password") or ""):
                    raise ValidationFailed("That is not this account's password.", fields={"password": "Check the password and try again."})
                refund_rate("login", key)
                user = services.verify_email_token(token)
        except (ValidationFailed, Throttled) as exc:
            ctx.update(errors=exc.fields, error_message=exc.message)
            return render(request, "accounts/confirm_email.html", ctx, status=exc.status)
        if user is None:  # used in another window a moment ago
            return render(request, "accounts/verify_failed.html", status=400)
        login(request, user, backend="apps.accounts.backends.ContactBackend")
    elif services.verify_email_token(token) is None:
        return render(request, "accounts/verify_failed.html", status=400)
    else:
        user.refresh_from_db()
    messages.success(request, "Your email address is verified.")
    if services.apply_configured_admin(user):
        messages.success(request, "You are now an administrator of Called to Thrive.")
    return redirect("core:home")


@login_required
def profile(request):
    user = request.user
    prof, _ = ParticipantProfile.objects.get_or_create(user=user)
    ctx = {"profile": prof, "districts": District.objects.select_related("region"), "errors": {}}
    if request.method == "POST":
        name = (request.POST.get("full_name") or "").strip()
        if not name:
            ctx["errors"] = {"full_name": "Enter your name."}
            return render(request, "accounts/profile.html", ctx, status=422)
        user.full_name = name
        user.save(update_fields=["full_name", "updated_at"])
        prof.date_of_birth = opt_date(request.POST.get("date_of_birth"))
        prof.gender = request.POST.get("gender") or None
        prof.district = District.objects.filter(pk=request.POST.get("district")).first() if request.POST.get("district") else None
        prof.save()
        messages.success(request, "Profile saved.")
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", ctx)


@login_required
@require_POST
def profile_photo(request):
    """Upload (action=upload) or remove (action=remove) the signed-in user's profile photo."""
    user = request.user
    if request.POST.get("action") == "remove":
        services.remove_profile_photo(user)
        messages.success(request, "Profile photo removed.")
        return redirect("accounts:profile")
    try:
        check_rate("photo_upload", str(user.pk))
        services.set_profile_photo(user, request.FILES.get("photo"))
    except (ValidationFailed, Throttled) as exc:
        prof, _ = ParticipantProfile.objects.get_or_create(user=user)
        ctx = {"profile": prof, "districts": District.objects.select_related("region"), "errors": {},
               "photo_error": exc.message}
        return render(request, "accounts/profile.html", ctx, status=exc.status)
    messages.success(request, "Profile photo updated.")
    return redirect("accounts:profile")


@login_required
@require_GET
def photo(request, user_id):
    """Serve a profile photo to people allowed to see it; everyone else gets "not found"."""
    from apps.cohorts.policies import can_view_photo

    owner = get_object_or_404(User, pk=user_id)
    if not owner.photo_updated_at or not can_view_photo(request.user, owner):
        raise Http404
    item = ProfilePhoto.objects.filter(user=owner).first()
    if item is None:
        raise Http404
    response = HttpResponse(bytes(item.image), content_type=item.content_type)
    response["X-Content-Type-Options"] = "nosniff"
    # NoStoreAuthenticatedMiddleware marks it no-store, like every signed-in page (decision D06).
    return response


@login_required
@require_POST
def switch_role(request):
    role = request.POST.get("role")
    if role in request.user.role_set():
        request.session["active_role"] = role  # same user identity, different navigation
    return redirect("core:home")


@login_required
def apply_facilitator(request):
    profile = FacilitatorProfile.objects.filter(user=request.user).first()
    if request.method == "POST":
        services.apply_as_facilitator(request.user, request.POST.get("note", ""))
        request.session["active_role"] = "facilitator"
        messages.success(request, "Thank you. An administrator will review your facilitator application.")
        return redirect("facilitator:cohorts")
    return render(request, "accounts/apply_facilitator.html", {"profile": profile})


class VerifiedPasswordResetForm(PasswordResetForm):
    """Recovery uses verified channels only (FR01)."""

    def get_users(self, email):
        return User.objects.filter(email__iexact=email, email_verified_at__isnull=False, status="active")

    def send_mail(self, *args, **kwargs):
        # A failed send is logged; the page still says "sent" so it never reveals which addresses exist.
        try:
            super().send_mail(*args, **kwargs)
        except Exception:
            logging.getLogger("ctt.accounts").exception("password_reset_send_failed")


class PasswordResetView(auth_views.PasswordResetView):
    form_class = VerifiedPasswordResetForm
    template_name = "registration/password_reset_form.html"
    success_url = reverse_lazy("accounts:password_reset_done")
    email_template_name = "registration/password_reset_email.txt"

    def post(self, request, *args, **kwargs):
        try:
            check_rate("password_reset", client_ip(request))
            check_rate("password_reset_email", _contact_key(request.POST.get("email", "")))
        except Throttled as exc:
            return render(request, "error.html", {"error": exc}, status=429)
        return super().post(request, *args, **kwargs)


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "registration/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")
