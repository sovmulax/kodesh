from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from .forms import UserCreateForm, UserUpdateForm
from .models import User


def can_manage(editor, user):
    """Seul un superutilisateur peut modifier un superutilisateur : sinon, en changeant
    son mot de passe, un administrateur pourrait s'approprier tous les droits."""
    return editor.is_superuser or not user.is_superuser


def _managed_user(request, pk):
    user = get_object_or_404(User.objects.prefetch_related("groups"), pk=pk)
    if not can_manage(request.user, user):
        raise PermissionDenied
    return user


@login_required
@permission_required("accounts.view_user", raise_exception=True)
def user_list(request):
    users = list(User.objects.prefetch_related("groups").order_by("-is_active", "last_name", "first_name", "username"))
    can_change = request.user.has_perm("accounts.change_user")
    for user in users:
        user.editable = can_change and can_manage(request.user, user)
    active = sum(user.is_active for user in users)
    return render(
        request,
        "accounts/user_list.html",
        {"users": users, "active_count": active, "inactive_count": len(users) - active},
    )


@login_required
@permission_required("accounts.add_user", raise_exception=True)
def user_create(request):
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(
            request,
            f"Compte « {user.username} » créé. Transmettez-lui son mot de passe provisoire : "
            "il pourra le changer dans « Mon mot de passe ».",
        )
        return redirect("accounts:user_list")
    return render(request, "accounts/user_create.html", {"form": form})


def _user_page(request, account, *, form=None, password_form=None, status=200):
    return render(
        request,
        "accounts/user_update.html",
        {
            "account": account,
            "form": form or UserUpdateForm(instance=account, editor=request.user),
            "password_form": password_form or SetPasswordForm(account),
            "is_self": account.pk == request.user.pk,
        },
        status=status,
    )


@login_required
@permission_required("accounts.change_user", raise_exception=True)
def user_update(request, pk):
    account = _managed_user(request, pk)
    if request.method != "POST":
        return _user_page(request, account)
    form = UserUpdateForm(request.POST, instance=account, editor=request.user)
    if not form.is_valid():
        # Le formulaire a pu modifier l'objet : on recharge celui de la base pour l'en-tête.
        return _user_page(request, _managed_user(request, pk), form=form, status=400)
    form.save()
    messages.success(request, f"Compte « {account.username} » enregistré.")
    return redirect("accounts:user_list")


@login_required
@permission_required("accounts.change_user", raise_exception=True)
@require_POST
def user_set_password(request, pk):
    account = _managed_user(request, pk)
    if account.pk == request.user.pk:
        return redirect("accounts:password_change")
    form = SetPasswordForm(account, request.POST)
    if not form.is_valid():
        return _user_page(request, account, password_form=form, status=400)
    form.save()
    messages.success(
        request,
        f"Mot de passe de « {account.username} » remplacé ; ses sessions ouvertes sont fermées. "
        "Transmettez-lui le nouveau mot de passe.",
    )
    return redirect("accounts:user_update", pk=account.pk)


class PasswordChangeView(SuccessMessageMixin, auth_views.PasswordChangeView):
    """Chaque utilisateur change son propre mot de passe."""

    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("productions:dashboard")
    success_message = "Votre mot de passe a été changé."
