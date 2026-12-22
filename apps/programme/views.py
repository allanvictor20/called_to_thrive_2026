"""Administrator console: facilitator approval, partners and affiliations, geography, cohort oversight."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.accounts import services as account_services
from apps.accounts.models import FacilitatorProfile, User, UserRole, normalize_phone
from apps.cohorts import services as cohort_services
from apps.cohorts.models import Cohort
from apps.cohorts.policies import require_admin
from apps.core.errors import DomainError, NotFound, ValidationFailed
from apps.reporting.services import Filters, enrollment_rows, filtered_cohorts, summarize

from .models import District, Partner, PartnerFacilitator, Region


@login_required
def dashboard(request):
    require_admin(request.user)
    cohorts = filtered_cohorts(Filters())
    rows = enrollment_rows(cohorts)
    return render(request, "admin_console/dashboard.html", {
        "summary": summarize(rows, cohorts),
        "needing_lead": cohort_services.cohorts_needing_lead(),
        "pending": FacilitatorProfile.objects.filter(approval_status="pending").count(),
        "recent_cohorts": Cohort.objects.select_related("partner", "district").order_by("-created_at")[:8],
    })


@login_required
def facilitators(request):
    require_admin(request.user)
    if request.method == "POST":
        profile = FacilitatorProfile.objects.filter(pk=request.POST.get("profile")).select_related("user").first()
        if profile is None:
            raise NotFound("Facilitator not found.")
        try:
            account_services.set_facilitator_status(request.user, profile, request.POST.get("status", ""))
            messages.success(request, f"{profile.user.full_name}: {profile.get_approval_status_display().lower()}.")
            if profile.approval_status != FacilitatorProfile.APPROVED:
                leading = list(cohort_services.open_cohorts_led_by(profile.user))
                if leading:
                    names = ", ".join(c.name for c in leading)
                    messages.warning(request, f"{profile.user.full_name} was the lead of {names}. Open each cohort under Overview and assign a new lead.")
        except DomainError as exc:
            messages.error(request, exc.message)
        back = request.POST.get("return_status", "")
        url = reverse("admin_console:facilitators")
        if back in {"pending", "approved", "suspended", "rejected", "all"}:
            url += f"?status={back}"
        return redirect(url)
    status = request.GET.get("status", "pending")
    profiles = FacilitatorProfile.objects.select_related("user", "approved_by").order_by("-created_at")
    if status != "all":
        profiles = profiles.filter(approval_status=status)
    filters = [("pending", "Waiting for review"), ("approved", "Approved"), ("suspended", "Suspended"), ("rejected", "Rejected"), ("all", "All")]
    return render(request, "admin_console/facilitators.html", {
        "profiles": profiles.prefetch_related("user__affiliations__partner"), "status": status, "filters": filters,
    })


@login_required
def partners(request):
    require_admin(request.user)
    ctx = {"data": {}, "errors": {}}
    if request.method == "POST":
        from . import services as geo

        ctx["data"] = request.POST
        try:
            partner = geo.add_partner(request.user, request.POST.get("name"), request.POST.get("organisation_type"),
                                      request.POST.get("district"))
            messages.success(request, f"{partner.name} added.")
            return redirect("admin_console:partner", partner_id=partner.pk)
        except ValidationFailed as exc:
            ctx["errors"], ctx["error_message"] = exc.fields or {}, exc.message
    ctx["partners"] = Partner.objects.select_related("district").annotate(
        n_cohorts=Count("cohorts", distinct=True), n_facilitators=Count("affiliations", filter=Q(affiliations__status="active"), distinct=True)
    )
    ctx["districts"] = District.objects.select_related("region")
    return render(request, "admin_console/partners.html", ctx)


@login_required
def partner_detail(request, partner_id):
    require_admin(request.user)
    partner = Partner.objects.filter(pk=partner_id).first()
    if partner is None:
        raise NotFound("Partner not found.")
    edit_error = None
    if request.method == "POST":
        action = request.POST.get("action")
        from . import services as geo

        try:
            if action == "edit":
                geo.update_partner(request.user, partner, request.POST.get("name"), request.POST.get("organisation_type"),
                                   request.POST.get("district"))
                messages.success(request, "Partner details saved.")
            elif action == "archive":
                geo.set_partner_status(request.user, partner, "archived")
                messages.success(request, f"{partner.name} is archived. No new cohorts can be created for it.")
            elif action == "reactivate":
                geo.set_partner_status(request.user, partner, "active")
                messages.success(request, f"{partner.name} is active again.")
            elif action == "delete":
                name = partner.name
                geo.delete_partner(request.user, partner)
                messages.success(request, f"{name} deleted.")
                return redirect("admin_console:partners")
            else:
                user = User.objects.filter(pk=request.POST.get("user")).first()
                if user is None:
                    raise ValidationFailed("Choose a facilitator.")
                account_services.set_affiliation(request.user, partner, user, active=(action != "deactivate"))
                messages.success(request, "Affiliation updated.")
        except ValidationFailed as exc:
            if action == "edit":
                edit_error = (exc.message, exc.fields or {}, request.POST)
            else:
                messages.error(request, exc.message)
                return redirect("admin_console:partner", partner_id=partner.pk)
        except DomainError as exc:
            messages.error(request, exc.message)
            return redirect("admin_console:partner", partner_id=partner.pk)
        else:
            return redirect("admin_console:partner", partner_id=partner.pk)
        partner.refresh_from_db()
    affiliations = PartnerFacilitator.objects.filter(partner=partner).select_related("facilitator_user__facilitator_profile")
    candidates = User.objects.filter(roles__role="facilitator").exclude(pk__in=[a.facilitator_user_id for a in affiliations if a.status == "active"]).select_related("facilitator_profile").order_by("full_name")
    return render(request, "admin_console/partner_detail.html", {
        "partner": partner, "affiliations": affiliations, "candidates": candidates,
        "cohorts": partner.cohorts.select_related("district").order_by("-start_date"),
        "districts": District.objects.select_related("region"),
        "edit_message": edit_error[0] if edit_error else None,
        "errors": edit_error[1] if edit_error else {},
        "data": edit_error[2] if edit_error else {
            "name": partner.name, "organisation_type": partner.organisation_type,
            "district": str(partner.district_id or ""),
        },
    })


@login_required
def geography(request):
    from . import services as geo

    require_admin(request.user)
    if request.method == "POST":
        action = request.POST.get("action")
        name = request.POST.get("name", "")
        try:
            if action == "region":
                r = geo.add_region(request.user, name)
                messages.success(request, f"Region {r.name} added.")
            elif action == "district":
                region = Region.objects.filter(pk=request.POST.get("region")).first()
                d = geo.add_district(request.user, region, name)
                messages.success(request, f"District {d.name} added to {d.region.name}.")
            elif action == "rename_region":
                r = geo.rename_region(request.user, geo.get_region(request.POST.get("region")), name)
                messages.success(request, f"Region renamed to {r.name}.")
            elif action == "delete_region":
                r = geo.get_region(request.POST.get("region"))
                geo.delete_region(request.user, r)
                messages.success(request, f"Region {r.name} deleted.")
            elif action == "update_district":
                region = Region.objects.filter(pk=request.POST.get("region")).first()
                d = geo.update_district(request.user, geo.get_district(request.POST.get("district")), name, region)
                messages.success(request, f"District {d.name} saved in {d.region.name}.")
            elif action == "delete_district":
                d = geo.get_district(request.POST.get("district"))
                geo.delete_district(request.user, d)
                messages.success(request, f"District {d.name} deleted.")
        except DomainError as exc:
            messages.error(request, exc.message)
        return redirect("admin_console:geography")
    regions = list(Region.objects.prefetch_related("districts"))
    usage = {d.pk: geo.usage_text(geo.district_usage(d)) for r in regions for d in r.districts.all()}
    return render(request, "admin_console/geography.html", {"regions": regions, "usage": usage})


@login_required
def cohort_oversight(request, cohort_id):
    """Programme state for one cohort. No personal response content is shown to administrators."""
    require_admin(request.user)
    cohort = Cohort.objects.select_related("partner", "district__region", "curriculum_version").filter(pk=cohort_id).first()
    if cohort is None:
        raise NotFound("Cohort not found.")
    if request.method == "POST":
        try:
            if request.POST.get("action") == "assign_lead":
                new_lead = User.objects.filter(pk=request.POST.get("user")).first()
                if new_lead is None:
                    raise NotFound("Facilitator not found.")
                cohort_services.assign_facilitator(request.user, cohort, new_lead, "lead")
                messages.success(request, f"{new_lead.full_name} now leads this cohort.")
            else:
                cohort_services.change_cohort_status(
                    request.user, cohort, request.POST.get("to_status", ""), reason=request.POST.get("reason", ""), reviewed=request.POST.get("reviewed") == "1"
                )
                messages.success(request, "Cohort status updated.")
        except DomainError as exc:
            messages.error(request, exc.message)
        return redirect("admin_console:cohort", cohort_id=cohort.pk)
    rows = enrollment_rows([cohort])
    return render(request, "admin_console/cohort.html", {
        "cohort": cohort, "rows": rows, "summary": summarize(rows, [cohort]),
        "transitions": sorted(Cohort.TRANSITIONS.get(cohort.status, set())),
        "facilitators": cohort.facilitator_assignments.filter(ended_at__isnull=True).select_related("facilitator_user"),
        "events": cohort.status_events.select_related("changed_by"),
        "photo_versions": account_services.photo_versions(r["participant_user_id"] for r in rows),
        "has_working_lead": cohort_services.has_working_lead(cohort),
        "lead_candidates": User.objects.filter(
            facilitator_profile__approval_status="approved", affiliations__partner=cohort.partner, affiliations__status="active",
        ).exclude(pk=getattr(cohort.lead, "pk", None)).order_by("full_name").distinct(),
    })


@login_required
def administrators(request):
    require_admin(request.user)
    error_message, errors, data = None, {}, {}
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add":
                data = {"email": request.POST.get("email", "")}
                target = account_services.grant_admin_by_email(request.user, data["email"])
                messages.success(request, f"{target.full_name} is now an administrator.")
                return redirect("admin_console:administrators")
            if action == "remove":
                target = User.objects.filter(pk=request.POST.get("user")).first()
                if target is None:
                    raise NotFound("Account not found.")
                account_services.revoke_admin(request.user, target)
                messages.success(request, f"{target.full_name} is no longer an administrator.")
                return redirect("admin_console:administrators")
        except ValidationFailed as exc:
            error_message, errors = exc.message, exc.fields or {}
            if action == "remove":
                messages.error(request, exc.message)
                return redirect("admin_console:administrators")
        except DomainError as exc:
            messages.error(request, exc.message)
            return redirect("admin_console:administrators")
    admin_roles = UserRole.objects.filter(role=UserRole.ADMIN).select_related("user").order_by("user__full_name")
    admins = [r.user for r in admin_roles]
    admin_since = {r.user_id: r.created_at for r in admin_roles}
    configured = account_services.configured_admin_emails()
    return render(request, "admin_console/administrators.html", {
        "admins": admins,
        "admin_since": admin_since,
        "configured": configured,
        "error_message": error_message,
        "errors": errors,
        "data": data,
    })


ACCOUNTS_SHOWN = 50


@login_required
def accounts(request):
    """Find a person by name, email or phone to help them get back into their account."""
    require_admin(request.user)
    query = (request.GET.get("q") or "").strip()
    people = User.objects.prefetch_related("roles").order_by("-created_at")
    if query:
        match = Q(full_name__icontains=query) | Q(email__icontains=query) | Q(phone_e164__icontains=query)
        phone = normalize_phone(query)  # so 0772 123456 finds +256772123456
        if phone and any(ch.isdigit() for ch in phone):
            match |= Q(phone_e164__icontains=phone)
        people = people.filter(match)
    return render(request, "admin_console/accounts.html", {
        "people": people[:ACCOUNTS_SHOWN], "total": people.count(), "shown": ACCOUNTS_SHOWN, "query": query,
    })


@login_required
def account_password(request, user_id):
    require_admin(request.user)
    person = User.objects.filter(pk=user_id).first()
    if person is None:
        raise NotFound("Account not found.")
    ctx = {"person": person, "problem": account_services.password_help_problem(request.user, person), "errors": {}}
    status = 200
    if request.method == "POST":
        try:
            if request.POST.get("action") == "link":
                # Shown on this response only: never put in a message, the session or the log.
                ctx["reset_link"] = account_services.create_password_reset_link(request.user, person, request)
            elif request.POST.get("action") == "set":
                account_services.set_password_for(
                    request.user, person, request.POST.get("new_password", ""), request.POST.get("confirm_password", "")
                )
                messages.success(request, f"{person.full_name}'s password is changed. They are signed out everywhere.")
                return redirect("admin_console:accounts")
        except ValidationFailed as exc:
            ctx["errors"], ctx["error_message"], status = exc.fields, exc.message, exc.status
    return render(request, "admin_console/account_password.html", ctx, status=status)
