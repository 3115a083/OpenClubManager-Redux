import pyotp
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from club.models import Access, Club, Group, Member, TwoFactor
from club.security import cipher, generate_recovery_codes

@override_settings(REDUX_LEGACY_FINANCE=False, REDUX_MEMBER_PORTAL=False, REQUIRE_PRIVILEGED_MFA=False,
    STORAGES={'default': {'BACKEND':'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class UiRecoveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.club = Club.objects.create(name='Demo')
        cls.other = Club.objects.create(name='Other')
        cls.user = get_user_model().objects.create_user(username='manager', password='synthetic-password-for-tests')
        cls.access = Access.objects.create(club=cls.club, user=cls.user, role='admin')
        cls.group = Group.objects.create(club=cls.club, name='Training')
        cls.foreign = Group.objects.create(club=cls.other, name='Foreign')
    def setUp(self):
        self.client.force_login(self.user)
    def test_minimal_member_and_duplicate_number(self):
        url = reverse('create', args=['mitglieder'])
        response = self.client.post(url, {'first_name':'Ada','last_name':'Test','groups':[str(self.group.pk)]})
        self.assertEqual(response.status_code, 302)
        member = Member.objects.get(club=self.club)
        self.assertEqual(member.number, 'M-0001')
        self.assertEqual(member.status,'active')
        self.assertEqual(list(member.groups.all()), [self.group])
        self.assertEqual(self.client.post(url, {'first_name':'B','last_name':'Test'}).status_code,302)
        self.assertEqual(Member.objects.get(first_name='B').number,'M-0002')
        response = self.client.post(url, {'first_name':'C','last_name':'Test','number':member.number})
        self.assertFormError(response.context['form'],'number','Diese Mitgliedsnummer ist bereits vergeben.')
        response = self.client.post(url, {'first_name':'C','last_name':'Test','groups':[str(self.foreign.pk)]})
        self.assertTrue(response.context['form'].errors['groups'])
        response = self.client.post(url, {'first_name':'C'})
        self.assertTrue(response.context['form'].errors['last_name'])
        self.assertContains(response,'role="alert"')
    def test_module_settings_access_and_shortcuts(self):
        response = self.client.get('/')
        self.assertContains(response,'?kind=expense')
        self.assertNotContains(response,'href="/familien/"')
        self.assertNotContains(response,'class="language-switch"')
        self.assertContains(self.client.get(reverse('app_settings')),'class="language-switch"')
        self.assertEqual(self.client.post(reverse('app_settings'),{'modules':['family','groups']}).status_code,302)
        self.club.refresh_from_db()
        self.assertIn('events',self.club.hidden_modules)
        self.assertNotIn('family',self.club.hidden_modules)
        response=self.client.get('/')
        self.assertNotContains(response,'href="/termine/"')
        self.assertContains(response,'href="/familien/"')
        self.assertEqual(self.client.get(reverse('redux_book')+'?kind=expense').context['form'].initial['kind'],'expense')
        self.assertEqual(self.client.get('/sw.js').headers['Service-Worker-Allowed'],'/')
        self.access.role='treasurer';self.access.save()
        self.assertEqual(self.client.post(reverse('app_settings'),{'modules':[]}).status_code,404)
    def test_recovery_codes_enable_replace_and_replay(self):
        factor = TwoFactor.objects.create(user=self.user,secret=cipher().encrypt(pyotp.random_base32().encode()),enabled=False)
        otp = pyotp.TOTP(cipher().decrypt(bytes(factor.secret)).decode()).now()
        response = self.client.post(reverse('account'), {'action':'confirm-mfa','otp':otp})
        self.assertEqual(response.status_code,200)
        codes=response.context['codes']
        self.assertEqual(len(set(codes)),10)
        self.assertEqual(factor.recovery_codes.count(),10)
        self.assertNotIn(codes[0].replace('-',''),list(factor.recovery_codes.values_list('digest',flat=True)))
        self.assertEqual(response.headers['Cache-Control'],'no-store, private')
        self.client.logout()
        login={'email':'manager','password':'synthetic-password-for-tests'}
        self.assertEqual(self.client.post(reverse('login'),login).url,reverse('login_otp'))
        self.assertEqual(self.client.post(reverse('login_otp'),{'recovery_code':codes[0]}).url,reverse('account'))
        self.assertEqual(factor.recovery_codes.count(),9)
        self.assertEqual(self.client.post(reverse('account'),{'action':'replace-mfa','password':login['password']}).status_code,302)
        secret=self.client.get(reverse('account')).context['replacement_secret']
        response=self.client.post(reverse('account'),{'action':'confirm-replacement','password':login['password'],'otp':pyotp.TOTP(secret).now()})
        self.assertEqual(len(response.context['codes']),10)
        self.assertNotIn('recovery_verified_at',self.client.session)
        self.client.logout()
        self.client.post(reverse('login'),login)
        response=self.client.post(reverse('login_otp'),{'recovery_code':codes[0]})
        self.assertEqual(response.status_code,200)
        self.assertNotIn('_auth_user_id',self.client.session)
        self.assertEqual(factor.recovery_codes.count(),10)
    def test_existing_factor_has_regeneration(self):
        secret=pyotp.random_base32()
        factor=TwoFactor.objects.create(user=self.user,secret=cipher().encrypt(secret.encode()),enabled=True)
        session=self.client.session;session['mfa_generation']=str(factor.generation);session.save()
        old=generate_recovery_codes(factor)
        response=self.client.post(reverse('account'),{'action':'recovery-codes','password':'synthetic-password-for-tests','otp':pyotp.TOTP(secret).now()})
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.context['codes']),10)
        self.assertNotEqual(old,response.context['codes'])
