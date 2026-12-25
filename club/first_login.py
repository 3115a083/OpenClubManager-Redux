import re
import secrets

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _, gettext_noop
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .models import Access, Club, FirstLoginRequired
from .security import audit


class FirstLoginForm(forms.Form):
    username = forms.CharField(label=_('Benutzername'), min_length=3, max_length=150,
                               widget=forms.TextInput(attrs={'autocomplete': 'username'}))
    email = forms.EmailField(label=_('E-Mail-Adresse'), max_length=150)
    club_name = forms.CharField(label=_('Vereinsname'), max_length=160)
    password = forms.CharField(label=_('Neues Passwort'), max_length=128, strip=False,
                               widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    password_confirm = forms.CharField(label=_('Passwort wiederholen'), max_length=128, strip=False,
                                       widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_username(self):
        name = self.cleaned_data['username'].lower()
        if name == 'admin' or not re.fullmatch(r'[a-z0-9._-]+', name):
            raise ValidationError(_('Wähle einen neuen Benutzernamen aus Buchstaben, Zahlen, Punkten, Unterstrichen oder Bindestrichen.'))
        if get_user_model().objects.filter(username__iexact=name).exclude(pk=self.user.pk).exists():
            raise ValidationError(_('Dieser Benutzername ist bereits vergeben.'))
        return name

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if get_user_model().objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise ValidationError(_('Diese E-Mail-Adresse ist bereits vergeben.'))
        return email

    def clean(self):
        data = super().clean()
        password = data.get('password')
        if password:
            candidate = get_user_model()(username=data.get('username', ''), email=data.get('email', ''))
            try:
                validate_password(password, candidate)
            except ValidationError as exc:
                self.add_error('password', exc)
        if password != data.get('password_confirm'):
            self.add_error('password_confirm', _('Die Passwörter stimmen nicht überein.'))
        return data


@login_required
@sensitive_post_parameters('password', 'password_confirm')
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def first_login(request):
    user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
    if not secrets.compare_digest(request.session.get('_auth_user_hash', ''), user.get_session_auth_hash()):
        logout(request)
        return redirect('login')
    marker = FirstLoginRequired.objects.filter(user=user, completed_at__isnull=True).first()
    if not marker:
        return redirect('account')
    form = FirstLoginForm(request.POST if request.method == 'POST' else None, user=user)
    if request.method == 'POST' and form.is_valid():
        user.username = form.cleaned_data['username']
        user.email = form.cleaned_data['email']
        user.set_password(form.cleaned_data['password'])
        user.save(update_fields=['username', 'email', 'password'])
        club = Club.objects.create(name=form.cleaned_data['club_name'])
        Access.objects.create(club=club, user=user, role='admin')
        marker.completed_at = timezone.now()
        marker.save(update_fields=['completed_at'])
        update_session_auth_hash(request, user)
        request.session['club_id'] = str(club.pk)
        audit(request, gettext_noop('Erstzugang eingerichtet'), club=club)
        messages.success(request, _('Dein Zugang wurde eingerichtet. Aktiviere jetzt die Zwei-Faktor-Anmeldung.'))
        return redirect('account')
    return render(request, 'auth/first_login.html', {'form': form, 'first_login_required': True})
