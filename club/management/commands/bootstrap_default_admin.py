from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from club.models import Club, FirstLoginRequired, InstallationSetup


class Command(BaseCommand):
    help = 'Create the restricted first-login administrator on a completely empty Redux installation.'

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.REDUX_BOOTSTRAP_ADMIN:
            return
        User = get_user_model()
        setup, _ = InstallationSetup.objects.select_for_update().get_or_create(pk=1)
        # Never overwrite existing installations or an outstanding token-based setup.
        if setup.completed_at or setup.token_hash or User.objects.exists() or Club.objects.exists():
            return
        user = User.objects.create_user(username='admin', password='admin')
        FirstLoginRequired.objects.create(user=user)
        setup.completed_at = timezone.now()
        setup.save(update_fields=['completed_at'])
        self.stdout.write('Restricted initial administrator created. Complete first login in a private network.')
