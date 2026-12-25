from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model


def find_login_user(identifier):
    User = get_user_model()
    name = (identifier or '').strip().lower()
    user = User.objects.filter(username=name).first()
    if user is not None:
        return user
    # The initial administrator has a separate username and recovery email.
    # Never choose arbitrarily between duplicate email addresses.
    if '@' in name:
        matches = list(User.objects.filter(email__iexact=name)[:2])
        if len(matches) == 1:
            return matches[0]
    return None


class EmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        user = find_login_user(username)
        if user is None:
            get_user_model()().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
