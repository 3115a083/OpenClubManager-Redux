import base64
import hashlib
import time
from datetime import timedelta
from cryptography.fernet import Fernet
import pyotp
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import Audit, Passkey, Throttle, TwoFactor


def mfa_user_ids():
    return TwoFactor.objects.filter(enabled=True).order_by().values_list('user_id', flat=True).union(
        Passkey.objects.order_by().values_list('user_id', flat=True)
    )


def recent_passkey(request):
    verified_at = request.session.get('passkey_verified_at', 0)
    key_id = request.session.get('passkey_id')
    return bool(key_id and 0 <= time.time() - verified_at <= 300
                and Passkey.objects.filter(pk=key_id, user=request.user).exists())

def cipher():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(('mfa:' + settings.SECRET_KEY).encode()).digest()))

def audit(request, action, obj=None, club=None):
    Audit.objects.create(club=club or getattr(request, 'club', None), actor=request.user if request.user.is_authenticated else None, action=action, object_type=type(obj).__name__ if obj else '', object_id=str(obj.pk) if obj else '')
    from django.conf import settings
    from .models import Member, Event, Task, Minutes
    if settings.REDUX_WEBHOOK_URL and isinstance(obj,(Member,Event,Task,Minutes)):
        from ledger.models import Outbox
        Outbox.objects.create(club=obj.club,topic=type(obj).__name__.lower()+".changed",object_id=obj.pk)

def throttle(namespace, value, limit=5, seconds=900):
    key = hashlib.sha256((namespace + ':' + value.lower()).encode()).hexdigest()
    with transaction.atomic():
        obj, _ = Throttle.objects.select_for_update().get_or_create(key=key)
        if obj.window < timezone.now() - timedelta(seconds=seconds):
            obj.count = 0
            obj.window = timezone.now()
        obj.count += 1
        obj.save()
        return obj.count > limit

def clear_throttle(namespace, value):
    key = hashlib.sha256((namespace + ':' + value.lower()).encode()).hexdigest()
    Throttle.objects.filter(key=key).delete()

def verify_totp(user, code):
    with transaction.atomic():
        mfa = TwoFactor.objects.select_for_update().filter(user=user, enabled=True).first()
        if not mfa or not code or len(code) != 6 or not code.isdigit(): return False
        totp = pyotp.TOTP(cipher().decrypt(bytes(mfa.secret)).decode())
        current = int(time.time()) // 30
        for step in (current - 1, current, current + 1):
            if step > mfa.last_step and pyotp.utils.strings_equal(totp.at(step * 30), code):
                mfa.last_step = step
                mfa.save(update_fields=['last_step'])
                return True
        return False


def _recovery_digest(factor, code):
    import hmac
    return hmac.new(settings.SECRET_KEY.encode(), f'recovery:{factor.pk}:{code}'.encode(), hashlib.sha256).hexdigest()


def generate_recovery_codes(factor):
    """Replace all codes atomically; the caller must authorize factor management."""
    import secrets
    from .models import RecoveryCode
    with transaction.atomic():
        factor = TwoFactor.objects.select_for_update().get(pk=factor.pk, enabled=True)
        raw_codes = [secrets.token_hex(10).upper() for _ in range(10)]
        factor.recovery_codes.all().delete()
        RecoveryCode.objects.bulk_create([
            RecoveryCode(factor=factor, digest=_recovery_digest(factor, code)) for code in raw_codes
        ])
    return ['-'.join(code[i:i+5] for i in range(0, 20, 5)) for code in raw_codes]


def verify_recovery_code(user, code):
    import re
    from .models import RecoveryCode
    if len(code) > 40:
        return False
    normalized = code.replace('-', '').replace(' ', '').upper()
    if not re.fullmatch(r'[0-9A-F]{20}', normalized):
        return False
    with transaction.atomic():
        factor = TwoFactor.objects.select_for_update().filter(user=user, enabled=True).first()
        if not factor:
            return False
        count, _ = RecoveryCode.objects.filter(factor=factor, digest=_recovery_digest(factor, normalized)).delete()
        return count == 1
