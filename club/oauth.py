"""Optional account-linked OAuth/OIDC. No automatic registration or email matching."""
import hashlib
import secrets
import time
from datetime import timedelta
from urllib.parse import urlsplit

from authlib.integrations.django_client import OAuth
from authlib.integrations.requests_client import OAuth2Session
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_noop
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_POST

from .models import Access, FirstLoginRequired, OAuthAttempt, OAuthIdentity, TwoFactor
from .passkey_views import _confirm_management
from .security import audit, throttle


LABELS = {'github': 'GitHub', 'oidc': 'OpenID Connect'}


def providers():
    return [dict(key=key, label=LABELS[key]) for key in LABELS if key in settings.REDUX_OAUTH_PROVIDERS]


def identity_enabled(pk, user):
    identity = OAuthIdentity.objects.filter(pk=pk, user=user).first()
    return bool(identity and settings.REDUX_OAUTH_PROVIDERS.get(identity.provider, {}).get('issuer') == identity.issuer)


def config(provider):
    if provider not in settings.REDUX_OAUTH_PROVIDERS:
        raise Http404
    return settings.REDUX_OAUTH_PROVIDERS[provider]


def https_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == 'https' and bool(parts.hostname) and not parts.username
                and not parts.password and not parts.fragment and not parts.query)
    except (TypeError, ValueError):
        return False


class NoRedirectOAuthSession(OAuth2Session):
    """Never forward a token, authorization code, or client secret on redirects."""
    def request(self, method, url, **kwargs):
        if not https_url(url):
            raise ValueError('OAuth endpoint must use HTTPS')
        kwargs['allow_redirects'] = False
        response = super().request(method, url, **kwargs)
        if 300 <= response.status_code < 400:
            raise ValueError('OAuth endpoint redirects are not supported')
        return response


def origin(url):
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def client_for(provider, cfg):
    registry = OAuth()
    common = {'client_id': cfg['client_id'], 'client_secret': cfg['client_secret'],
              'client_kwargs': {'code_challenge_method': 'S256', 'default_timeout': (5, 10)}}
    if provider == 'github':
        common['client_kwargs'].update(scope='read:user', token_endpoint_auth_method='client_secret_post')
        registry.register(provider, authorize_url='https://github.com/login/oauth/authorize',
                          access_token_url='https://github.com/login/oauth/access_token', **common)
    else:
        common['client_kwargs'].update(scope='openid', token_endpoint_auth_method=cfg['token_auth_method'])
        registry.register(provider, server_metadata_url=cfg['issuer'].rstrip('/') + '/.well-known/openid-configuration', **common)
    client = registry.create_client(provider)
    client.client_cls = NoRedirectOAuthSession
    if provider == 'oidc':
        metadata = client.load_server_metadata()
        if metadata.get('issuer') != cfg['issuer'] or any(not https_url(metadata.get(field)) for field in
                ('authorization_endpoint', 'token_endpoint', 'jwks_uri')):
            raise ValueError('Invalid OIDC metadata')
        if origin(metadata['authorization_endpoint']) != origin(cfg['issuer']):
            raise ValueError('OIDC authorization endpoint must share the configured issuer origin')
        if 'S256' not in metadata.get('code_challenge_methods_supported', []):
            raise ValueError('OIDC provider must advertise S256 PKCE')
    return client


def fingerprint(cfg):
    # Includes client configuration, so a change invalidates pending flows.
    return hashlib.sha256(repr(sorted(cfg.items())).encode()).hexdigest()


def callback_url(provider):
    return settings.REDUX_OAUTH_ORIGIN + reverse('oauth_callback', args=[provider])


def _failure(request, destination='login'):
    messages.error(request, _('OAuth-Anmeldung oder Verknüpfung fehlgeschlagen.'))
    return redirect(destination)


def _state_hash(state):
    return hashlib.sha256(state.encode()).hexdigest()


def _clear_flow(request):
    flow = request.session.pop('oauth_flow', None)
    if flow:
        OAuthAttempt.objects.filter(pk=_state_hash(flow['state'])).delete()
        request.session.pop(f"_state_{flow['provider']}_{flow['state']}", None)
    return flow


@sensitive_variables()
def _start(request, provider, mode):
    cfg = config(provider)
    _clear_flow(request)
    request.session.pop('pending_totp', None)
    if throttle('oauth-start-ip', request.META.get('REMOTE_ADDR', ''), limit=60):
        return _failure(request, 'account' if mode == 'link' else 'login')
    state = secrets.token_urlsafe(32)
    request.session.cycle_key()
    flow = {'state': state, 'provider': provider, 'mode': mode, 'expires': int(time.time()) + 300,
            'config': fingerprint(cfg), 'user_id': request.user.pk if mode == 'link' else None,
            'auth_hash': request.user.get_session_auth_hash() if mode == 'link' else None}
    try:
        client = client_for(provider, cfg)
        kwargs = {'state': state}
        if provider == 'github':
            kwargs['allow_signup'] = 'false'
            kwargs['prompt'] = 'select_account'
        else:
            kwargs['prompt'] = 'login'
        response = client.authorize_redirect(request, callback_url(provider), **kwargs)
    except Exception:
        # Never surface provider errors, response bodies, codes or credentials.
        return _failure(request, 'account' if mode == 'link' else 'login')
    OAuthAttempt.objects.filter(expires_at__lte=timezone.now()).delete()
    OAuthAttempt.objects.create(state_hash=_state_hash(state), expires_at=timezone.now() + timedelta(minutes=5))
    request.session['oauth_flow'] = flow
    response['Referrer-Policy'] = 'no-referrer'
    return response


@require_POST
def oauth_login(request, provider):
    if request.user.is_authenticated:
        return redirect('account')
    return _start(request, provider, 'login')


@login_required
@require_POST
@sensitive_post_parameters('password', 'otp')
def oauth_link(request, provider):
    config(provider)
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if (FirstLoginRequired.objects.filter(user=user, completed_at__isnull=True).exists()
                or ((Access.objects.filter(user=user).exclude(role='member').exists() or user.passkeys.exists())
                    and not TwoFactor.objects.filter(user=user, enabled=True).exists())):
            messages.error(request, _('Richte für die externe Anmeldung zuerst eine Authenticator-App ein.'))
            return redirect('account')
        error = _confirm_management(request, user)
        if error:
            messages.error(request, error)
            return redirect('account')
        if OAuthIdentity.objects.filter(user=user, provider=provider).exists():
            return _failure(request, 'account')
    return _start(request, provider, 'link')


@sensitive_variables()
def _subject(request, provider, cfg):
    client = client_for(provider, cfg)
    token = client.authorize_access_token(request, leeway=30)
    if provider == 'github':
        response = client.get('https://api.github.com/user', token=token,
                              headers={'Accept': 'application/vnd.github+json'})
        response.raise_for_status()
        subject = response.json().get('id')
        if type(subject) is not int or subject <= 0 or len(str(subject)) > 255:
            raise ValueError('Missing GitHub ID')
        return str(subject)
    # Authlib validates signature, audience, issuer, expiration, and nonce.
    claims = token.get('userinfo')
    if not token.get('id_token') or not claims or claims.get('iss') != cfg['issuer']:
        raise ValueError('Missing valid ID token')
    subject = claims.get('sub')
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise ValueError('Missing OIDC subject')
    return subject


@require_GET
@sensitive_variables()
def oauth_callback(request, provider):
    cfg = config(provider)
    flow = request.session.pop('oauth_flow', None)
    destination = 'account' if request.user.is_authenticated else 'login'
    state = request.GET.get('state', '')
    if (not flow or flow['provider'] != provider or time.time() >= flow['expires']
            or not state.isascii() or not secrets.compare_digest(flow['state'], state)
            or flow['config'] != fingerprint(cfg)
            or len(request.GET.getlist('state')) != 1 or len(request.GET.getlist('code')) != 1
            or (flow['mode'] == 'link' and (not request.user.is_authenticated
                or flow['user_id'] != request.user.pk
                or not secrets.compare_digest(flow['auth_hash'], request.user.get_session_auth_hash())))
            or (flow['mode'] == 'login' and request.user.is_authenticated)):
        if flow:
            OAuthAttempt.objects.filter(pk=_state_hash(flow['state'])).delete()
            request.session.pop(f"_state_{flow['provider']}_{flow['state']}", None)
        return _failure(request, destination)
    # Delete atomically before exchanging the code, including concurrent callbacks.
    if OAuthAttempt.objects.filter(pk=_state_hash(state), expires_at__gt=timezone.now()).delete()[0] != 1:
        return _failure(request, destination)
    try:
        subject = _subject(request, provider, cfg)
    except Exception:
        return _failure(request, destination)
    finally:
        request.session.pop(f'_state_{provider}_{state}', None)
    if flow['mode'] == 'link':
        try:
            with transaction.atomic():
                user = get_user_model().objects.select_for_update().get(pk=request.user.pk, is_active=True)
                if (FirstLoginRequired.objects.filter(user=user, completed_at__isnull=True).exists()
                        or not secrets.compare_digest(flow['auth_hash'], user.get_session_auth_hash())):
                    return _failure(request, destination)
                OAuthIdentity.objects.create(user=user, provider=provider, issuer=cfg['issuer'], subject=subject)
                audit(request, gettext_noop('OAuth-Konto verknüpft'))
        except (IntegrityError, get_user_model().DoesNotExist):
            return _failure(request, destination)
        messages.success(request, _('OAuth-Konto verknüpft.'))
        return redirect('account')
    identity = OAuthIdentity.objects.select_related('user').filter(provider=provider, issuer=cfg['issuer'],
                      subject=subject, user__is_active=True).first()
    if not identity or FirstLoginRequired.objects.filter(user=identity.user, completed_at__isnull=True).exists():
        return _failure(request)
    user = identity.user
    if Access.objects.filter(user=user).exclude(role='member').exists() and not TwoFactor.objects.filter(user=user, enabled=True).exists():
        messages.error(request, _('Richte für die externe Anmeldung zuerst eine Authenticator-App ein.'))
        return redirect('login')
    from .views import begin_primary_login
    response = begin_primary_login(request, user, oauth_identity_id=identity.pk)
    if response is None:
        messages.error(request, _('Verwende für dieses Konto die Anmeldung mit Passkey.'))
        return redirect('login')
    return response


@login_required
@require_POST
@sensitive_post_parameters('password', 'otp')
def oauth_unlink(request, pk):
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        identity = OAuthIdentity.objects.filter(pk=pk, user=user).first()
        if not identity:
            raise Http404
        error = _confirm_management(request, user)
        if error:
            messages.error(request, error)
            return redirect('account')
        identity.delete()
        audit(request, gettext_noop('OAuth-Verknüpfung entfernt'))
    if request.session.get('oauth_identity_id') == pk:
        logout(request)
        return redirect('login')
    messages.success(request, _('OAuth-Verknüpfung entfernt.'))
    return redirect('account')
