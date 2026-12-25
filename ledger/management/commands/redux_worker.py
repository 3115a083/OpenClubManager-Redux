import hashlib
import hmac
import json
import time
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction, close_old_connections
from django.utils import timezone
from club.models import Club
from ledger.models import Outbox, Entry, Report
from ledger.services import lock
from ledger.views import build_report
from ledger.integration import outbound

class Command(BaseCommand):
    help = "Deliver signed webhook events and archive the previous year's financial report."
    def add_arguments(self, parser):
        parser.add_argument("--watch",action="store_true")
    def handle(self,*args,**options):
        while True:
            if options["watch"]:close_old_connections()
            if settings.REDUX_WEBHOOK_URL:
                for key in Outbox.objects.filter(sent_at__isnull=True,attempts__lt=10).values_list("pk",flat=True)[:10]:
                    with transaction.atomic():
                        event=Outbox.objects.select_for_update().get(pk=key)
                        if event.sent_at or event.attempts>=10:continue
                        body=json.dumps({"id":str(event.pk),"topic":event.topic,"club":str(event.club_id),"object":str(event.object_id),"created_at":event.created_at.isoformat()},separators=(",",":")).encode()
                        digest=hmac.new(settings.REDUX_WEBHOOK_SECRET.encode(),body,hashlib.sha256).hexdigest()
                        event.attempts+=1
                        try:
                            outbound(settings.REDUX_WEBHOOK_URL,body,{"Content-Type":"application/json","X-Redux-Signature":"sha256="+digest})
                            event.sent_at=timezone.now()
                        except OSError:
                            self.stderr.write("Webhook delivery failed; retry scheduled.")
                        event.save(update_fields=["attempts","sent_at"])
            if settings.REDUX_AUTO_REPORT:
                year=timezone.localdate().year-1
                for club in Club.objects.all():
                    try:
                        with transaction.atomic():
                            lock(club)
                            if Entry.objects.filter(club=club,date__year=year).exists() and not Report.objects.filter(club=club,year=year).exists():
                                build_report(club,year)
                    except (OSError,ValueError):
                        self.stderr.write("Annual report could not be archived.")
            Path("/tmp/redux-worker-heartbeat").touch()
            if not options["watch"]:break
            time.sleep(60)
