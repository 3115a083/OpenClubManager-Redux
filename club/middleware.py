from urllib.parse import urlsplit
from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone
from .models import Access, Passkey, TwoFactor, FirstLoginRequired

class SecurityMiddleware:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        request.club = None
        request.role = None
        if request.path == '/sw.js':
            return self.secure_response(request, self.get_response(request))
        if request.user.is_authenticated:
            now = int(timezone.now().timestamp())
            if now - request.session.get('last_activity', now) > 1800 or now - request.session.get('login_time', now) > 28800:
                logout(request)
                return redirect('login')
            if now - request.session.get('last_activity', 0) >= 60:
                request.session['last_activity'] = now
            marker = FirstLoginRequired.objects.filter(user=request.user).first()
            if marker and (marker.completed_at is None or request.user.username == 'admin'):
                if request.path not in ('/erstlogin/', '/abmelden/', '/sprache/', '/healthz/') and not request.path.startswith('/static/'):
                    response = redirect('first_login')
                    response['Cache-Control'] = 'no-store, private'
                    return response
                return self.secure_response(request, self.get_response(request))
            oauth_id = request.session.get('oauth_identity_id')
            if oauth_id:
                from .oauth import identity_enabled
                if not identity_enabled(oauth_id, request.user):
                    logout(request)
                    return redirect('login')
            key_id = request.session.get('passkey_id')
            if key_id:
                # Removing this device also ends sessions authenticated with it.
                verified = Passkey.objects.filter(pk=key_id, user=request.user).exists()
                needs_reauthentication = not verified
            else:
                factor = TwoFactor.objects.filter(user=request.user, enabled=True).first()
                has_totp = bool(factor)
                verified = has_totp and request.session.get("mfa_generation") == str(factor.generation)
                needs_reauthentication = not verified and (has_totp or request.user.passkeys.exists())
            if needs_reauthentication and request.path != '/abmelden/':
                logout(request)
                return redirect('login')
            access = Access.objects.select_related('club').filter(user=request.user)
            chosen = access.filter(club_id=request.session.get('club_id')).first() if request.session.get('club_id') else None
            chosen = chosen or access.first()
            if chosen:
                request.club, request.role = chosen.club, chosen.role
            safe_paths = ('/konto/', '/abmelden/', '/verein-wechseln/', '/static/', '/healthz/', '/sprache/', '/anmelden/oauth/')
            if settings.REQUIRE_PRIVILEGED_MFA and request.role and request.role != 'member' and (not request.path.startswith(safe_paths) or request.path.startswith('/verein-wechseln/')) and not verified:
                return redirect('account')
        path=request.path
        if not settings.REDUX_LEGACY_FINANCE and (path.startswith("/bank/") or path.startswith("/beitraege/") or path.startswith("/beitragsarten/")):
            from django.http import Http404
            from django.http import HttpResponseNotFound
            return HttpResponseNotFound()
        if not settings.REDUX_MEMBER_PORTAL and (path.startswith("/mein-mitglied/") or (request.role=="member" and not path.startswith(safe_paths))):
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden()
        return self.secure_response(request, self.get_response(request))

    @staticmethod
    def secure_response(request, response):
        form_action = "'self'"
        if request.path in ('/anmelden/', '/konto/'):
            # Some browsers apply form-action to redirects of a form submission.
            # Permit only the explicitly configured provider origins on auth pages.
            for provider in settings.REDUX_OAUTH_PROVIDERS.values():
                parsed = urlsplit(provider['issuer'])
                form_action += f' {parsed.scheme}://{parsed.netloc}'
        response['Content-Security-Policy'] = f"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action {form_action}; frame-ancestors 'none'"
        response['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if not request.path.startswith('/static/'):
            response['Cache-Control'] = 'no-store, private'
        return response
