import io
import json
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import pyotp
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from requests import Response

from .models import Access, Club, FirstLoginRequired, OAuthAttempt, OAuthIdentity, TwoFactor
from .security import cipher


AUTH_SETTINGS = dict(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
    REQUIRE_PRIVILEGED_MFA=True, REDUX_MEMBER_PORTAL=False,
    STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
              'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
PASSWORD = 'Synthetic-first-password-2026!'


@override_settings(**AUTH_SETTINGS, REDUX_BOOTSTRAP_ADMIN=True)
class FirstLoginTests(TestCase):
    def bootstrap(self):
        call_command('bootstrap_default_admin', stdout=io.StringIO())

    def test_default_is_idempotent_and_restricted_until_rotation_and_mfa(self):
        self.bootstrap()
        self.bootstrap()
        user = get_user_model().objects.get()
        self.assertEqual(user.username, 'admin')
        self.assertTrue(user.check_password('admin'))
        self.assertFalse(user.is_superuser)
        self.assertFalse(Access.objects.exists())
        self.assertFalse(Club.objects.exists())
        other = Client()
        for client in (self.client, other):
            self.assertRedirects(client.post('/anmelden/', {'email': 'admin', 'password': 'admin'}), '/erstlogin/', fetch_redirect_response=False)
        for path in ('/', '/konto/', '/konto/passkeys/start/', '/einstellungen/', '/verein-wechseln/', '/finanzen/', '/anmelden/oauth/github/start/'):
            self.assertRedirects(self.client.get(path), '/erstlogin/', fetch_redirect_response=False)
            self.assertRedirects(self.client.post(path), '/erstlogin/', fetch_redirect_response=False)
        data = {'username': 'admin', 'email': 'owner@example.test', 'club_name': 'Testverein',
                'password': PASSWORD, 'password_confirm': PASSWORD}
        self.assertEqual(self.client.post('/erstlogin/', data).status_code, 200)
        self.assertTrue(FirstLoginRequired.objects.filter(completed_at__isnull=True).exists())
        data['username'] = 'vereinsleiter'
        self.assertEqual(self.client.post('/erstlogin/', {**data, 'password': 'admin', 'password_confirm': 'admin'}).status_code, 200)
        self.assertRedirects(self.client.post('/erstlogin/', data), '/konto/', fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertEqual(user.username, 'vereinsleiter')
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.check_password('admin'))
        self.assertEqual(Access.objects.get().role, 'admin')
        self.assertFalse(FirstLoginRequired.objects.filter(completed_at__isnull=True).exists())
        self.assertNotEqual(other.get('/').status_code, 200)
        self.assertNotIn('_auth_user_id', other.session)
        self.assertRedirects(self.client.get('/'), '/konto/', fetch_redirect_response=False)
        self.assertRedirects(self.client.post('/verein-wechseln/', {'name': 'Unexpected'}), '/konto/', fetch_redirect_response=False)
        self.client.post('/konto/', {'action': 'start-mfa', 'password': PASSWORD})
        from .security import cipher
        secret = cipher().decrypt(bytes(TwoFactor.objects.get(user=user).secret)).decode()
        self.client.post('/konto/', {'action': 'confirm-mfa', 'otp': pyotp.TOTP(secret).now()})
        self.assertEqual(self.client.get('/').status_code, 200)
        self.client.logout()
        self.assertRedirects(self.client.post('/anmelden/', {'email': 'owner@example.test', 'password': PASSWORD}), '/anmelden/code/', fetch_redirect_response=False)
        self.bootstrap()
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Client().post('/anmelden/', {'email': 'admin', 'password': 'admin'}).status_code, 200)

    def test_existing_installation_and_opt_out_never_create_default_user(self):
        get_user_model().objects.create_user(username='existing', password=PASSWORD)
        self.bootstrap()
        self.assertFalse(get_user_model().objects.filter(username='admin').exists())
        self.assertFalse(FirstLoginRequired.objects.exists())
        get_user_model().objects.all().delete()
        with override_settings(REDUX_BOOTSTRAP_ADMIN=False):
            self.bootstrap()
        self.assertFalse(get_user_model().objects.exists())

    def test_setup_token_is_not_overwritten(self):
        from .installation import prepare_setup
        prepare_setup('owner@example.test', 'Testverein', 'Owner')
        self.bootstrap()
        self.assertFalse(get_user_model().objects.exists())

    def test_first_login_csrf(self):
        self.bootstrap()
        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.get())
        self.assertEqual(client.post('/erstlogin/', {}).status_code, 403)


GITHUB_CONFIG = {'github': {'client_id': 'synthetic-id', 'client_secret': 'synthetic-secret',
                             'issuer': 'https://github.com', 'token_auth_method': 'client_secret_post'}}


def http_response(data):
    response = Response()
    response.status_code = 200
    response.headers['Content-Type'] = 'application/json'
    response._content = json.dumps(data).encode()
    return response


@override_settings(**AUTH_SETTINGS, REDUX_OAUTH_ORIGIN='https://club.example.test',
                   REDUX_OAUTH_PROVIDERS=GITHUB_CONFIG)
class OAuthTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='owner', email='owner@example.test', password=PASSWORD)
        self.totp = pyotp.TOTP(pyotp.random_base32())
        self.factor = TwoFactor.objects.create(user=self.user, enabled=True, secret=cipher().encrypt(self.totp.secret.encode()))
        self.club = Club.objects.create(name='Testverein')
        Access.objects.create(club=self.club, user=self.user, role='admin')
        self.identity = OAuthIdentity.objects.create(user=self.user, provider='github', issuer='https://github.com', subject='42')

    def start(self, client=None):
        client = client or self.client
        response = client.post(reverse('oauth_login', args=['github']))
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response['Location']).query)
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(query['redirect_uri'], ['https://club.example.test/anmelden/oauth/github/callback/'])
        self.assertEqual(query['scope'], ['read:user'])
        return query['state'][0], query['code_challenge'][0]

    def provider_response(self, session, request, **kwargs):
        self.assertFalse(kwargs.get("allow_redirects"))
        if request.url == 'https://github.com/login/oauth/access_token':
            from hashlib import sha256
            from base64 import urlsafe_b64encode
            params = parse_qs(request.body)
            self.assertEqual(params['code'], ['synthetic-code'])
            self.assertEqual(urlsafe_b64encode(sha256(params['code_verifier'][0].encode()).digest()).decode().rstrip('='), self.challenge)
            self.assertEqual(params['redirect_uri'], ['https://club.example.test/anmelden/oauth/github/callback/'])
            return http_response({'access_token': 'synthetic-access-token', 'token_type': 'Bearer', 'scope': 'read:user'})
        if request.url == 'https://api.github.com/user':
            self.assertEqual(request.headers['Authorization'], 'Bearer synthetic-access-token')
            return http_response({'id': 42, 'email': 'untrusted@example.test'})
        self.fail(f'Unexpected endpoint: {request.url}')

    def callback(self, state, client=None):
        client = client or self.client
        return client.get(reverse('oauth_callback', args=['github']), {'state': state, 'code': 'synthetic-code'})

    def test_github_pkce_requires_totp_and_never_stores_token(self):
        state, self.challenge = self.start()
        with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response):
            response = self.callback(state)
        self.assertRedirects(response, '/anmelden/code/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertNotIn('synthetic-access-token', str(dict(self.client.session)))
        self.assertFalse(OAuthAttempt.objects.exists())
        self.assertRedirects(self.client.post('/anmelden/code/', {'otp': self.totp.now()}), '/', fetch_redirect_response=False)
        self.assertEqual(self.client.session['oauth_identity_id'], self.identity.pk)
        self.assertEqual(self.client.get('/').status_code, 200)
        self.identity.delete()
        self.assertRedirects(self.client.get('/'), '/anmelden/', fetch_redirect_response=False)

    def test_state_is_bound_to_browser_and_one_use_and_unlinked_identity_is_denied(self):
        state, self.challenge = self.start()
        with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response) as send:
            self.assertRedirects(self.callback(state, Client()), '/anmelden/', fetch_redirect_response=False)
            send.assert_not_called()
            self.identity.delete()
            self.assertRedirects(self.callback(state), '/anmelden/', fetch_redirect_response=False)
            self.assertEqual(send.call_count, 2)
            self.assertRedirects(self.callback(state), '/anmelden/', fetch_redirect_response=False)
            self.assertEqual(send.call_count, 2)
        self.assertFalse(OAuthIdentity.objects.exists())
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_unlink_between_oauth_and_totp_invalidates_pending_login(self):
        state, self.challenge = self.start()
        with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response):
            self.callback(state)
        self.identity.delete()
        self.assertRedirects(self.client.post('/anmelden/code/', {'otp': self.totp.now()}), '/anmelden/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_link_requires_fresh_confirmation_and_explicit_account(self):
        self.identity.delete()
        self.client.force_login(self.user)
        session = self.client.session
        session['mfa_generation'] = str(self.factor.generation)
        session.save()
        endpoint = reverse('oauth_link', args=['github'])
        self.assertRedirects(self.client.post(endpoint, {'password': 'wrong'}), '/konto/', fetch_redirect_response=False)
        self.assertFalse(OAuthAttempt.objects.exists())
        response = self.client.post(endpoint, {'password': PASSWORD, 'otp': self.totp.now()})
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response['Location']).query)
        self.challenge = query['code_challenge'][0]
        with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response):
            self.assertRedirects(self.callback(query['state'][0]), '/konto/', fetch_redirect_response=False)
        self.assertEqual(OAuthIdentity.objects.get().user, self.user)
        self.assertEqual(OAuthIdentity.objects.get().subject, '42')

    def test_disabled_provider_and_csrf(self):
        with override_settings(REDUX_OAUTH_PROVIDERS={}):
            self.assertEqual(self.client.post(reverse('oauth_login', args=['github'])).status_code, 404)
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse('oauth_login', args=['github'])).status_code, 403)


OIDC_CONFIG = {'oidc': {'client_id': 'synthetic-oidc', 'client_secret': 'synthetic-secret',
                         'issuer': 'https://id.example.test/realms/club', 'token_auth_method': 'client_secret_basic'}}


@override_settings(**AUTH_SETTINGS, REDUX_OAUTH_ORIGIN='https://club.example.test', REDUX_OAUTH_PROVIDERS=OIDC_CONFIG)
class OIDCTests(TestCase):
    def setUp(self):
        from joserfc.jwk import RSAKey
        self.key = RSAKey.generate_key(2048, parameters={'kid': 'synthetic-key'})
        self.issuer = OIDC_CONFIG['oidc']['issuer']
        self.user = get_user_model().objects.create_user(username='owner', email='owner@example.test', password=PASSWORD)
        self.identity = OAuthIdentity.objects.create(user=self.user, provider='oidc', issuer=self.issuer, subject='fixed-subject')
        self.overrides = {}
        self.discovery_issuer = self.issuer

    def provider_response(self, session, request, **kwargs):
        self.assertFalse(kwargs.get("allow_redirects"))
        from joserfc import jwt
        import time
        if request.url == self.issuer + '/.well-known/openid-configuration':
            return http_response({'issuer': self.discovery_issuer, 'authorization_endpoint': self.issuer + '/auth',
                'token_endpoint': self.issuer + '/token', 'jwks_uri': self.issuer + '/keys',
                'id_token_signing_alg_values_supported': ['RS256'], 'code_challenge_methods_supported': ['S256']})
        if request.url == self.issuer + '/keys':
            return http_response({'keys': [self.key.as_dict()]})
        if request.url == self.issuer + '/token':
            from hashlib import sha256
            from base64 import urlsafe_b64encode
            params = parse_qs(request.body)
            self.assertEqual(urlsafe_b64encode(sha256(params['code_verifier'][0].encode()).digest()).decode().rstrip('='), self.challenge)
            self.assertEqual(params['redirect_uri'], ['https://club.example.test/anmelden/oauth/oidc/callback/'])
            now = int(time.time())
            claims = {'iss': self.issuer, 'sub': 'fixed-subject', 'aud': 'synthetic-oidc', 'iat': now,
                      'exp': now + 60, 'nonce': self.nonce}
            claims.update(self.overrides)
            id_token = jwt.encode({'alg': 'RS256', 'kid': 'synthetic-key'}, claims, self.key)
            return http_response({'access_token': 'synthetic-token', 'token_type': 'Bearer', 'id_token': id_token})
        self.fail(f'Unexpected endpoint: {request.url}')

    def flow(self):
        response = self.client.post(reverse('oauth_login', args=['oidc']))
        self.assertIn(self.issuer + '/auth?', response['Location'])
        query = parse_qs(urlsplit(response['Location']).query)
        self.challenge, self.nonce = query['code_challenge'][0], query['nonce'][0]
        return self.client.get(reverse('oauth_callback', args=['oidc']), {'state': query['state'][0], 'code': 'code'})

    def test_signed_oidc_token_login(self):
        with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response):
            self.assertRedirects(self.flow(), '/', fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
        self.assertNotIn('synthetic-token', str(dict(self.client.session)))

    def test_oidc_rejects_bad_nonce_audience_issuer_expiry_and_unknown_subject(self):
        for overrides in ({'nonce': 'wrong'}, {'aud': 'another-client'}, {'iss': 'https://wrong.test'},
                          {'exp': 1}, {'sub': 'unknown'}):
            with self.subTest(overrides=overrides):
                self.overrides = overrides
                with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response):
                    self.assertRedirects(self.flow(), '/anmelden/', fetch_redirect_response=False)
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_issuer_discovery_must_match_config(self):
        self.discovery_issuer = 'https://untrusted.example.test'
        with patch('requests.sessions.Session.send', autospec=True, side_effect=self.provider_response):
            self.assertRedirects(self.client.post(reverse('oauth_login', args=['oidc'])), '/anmelden/', fetch_redirect_response=False)
        self.assertFalse(OAuthAttempt.objects.exists())
