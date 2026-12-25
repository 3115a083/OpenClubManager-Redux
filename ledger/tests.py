from datetime import date,timedelta
from decimal import Decimal
import hashlib
import tempfile
import uuid
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,override_settings
from django.utils import timezone
from club.models import Club,Access,Member,Event
from .models import *
from .services import *

@override_settings(STORAGES={"default":{"BACKEND":"django.core.files.storage.FileSystemStorage"},"staticfiles":{"BACKEND":"django.contrib.staticfiles.storage.StaticFilesStorage"}},REDUX_API_ENABLED=True,REDUX_LEGACY_FINANCE=False,REDUX_MEMBER_PORTAL=False,REQUIRE_PRIVILEGED_MFA=False)
class LedgerTest(TestCase):
    def setUp(self):
        self.club=Club.objects.create(name="Club A")
        self.other=Club.objects.create(name="Club B")
        self.user=get_user_model().objects.create_user(username="treasurer",email="a@example.net",password="test-only-secret")
        self.access=Access.objects.create(club=self.club,user=self.user,role="treasurer")
        self.account=Account.objects.create(club=self.club,name="Cash")
        self.foreign=Account.objects.create(club=self.other,name="Other")
        self.member=Member.objects.create(club=self.club,first_name="Ada",last_name="Test",number="1",joined=date(2020,1,1))
        self.tariff=Tariff.objects.create(club=self.club,name="Annual",amount=Decimal("100"))
        self.year=timezone.localdate().year
        self.client.force_login(self.user)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.override=override_settings(REDUX_RECEIPT_ROOT=self.tmp.name);self.override.enable();self.addCleanup(self.override.disable)
    def demand(self):
        rows=planned_demands(self.club,self.year,self.tariff)
        generate(self.club,self.user,self.year,self.tariff,fingerprint(rows))
        return Demand.objects.get(club=self.club)
    def entry(self,**kwargs):
        data=dict(request_id=uuid.uuid4(),kind="income",account=self.account,amount=Decimal("20.00"),date=timezone.localdate(),text="Test")
        data.update(kwargs);return book(self.club,self.user,**data)
    def test_partial_dues_and_reverse(self):
        d=self.demand()
        e=self.entry(kind="payment",allocations=[(d,Decimal("20"))])
        self.assertEqual(outstanding(d),Decimal("80"))
        reverse(self.club,self.user,e,uuid.uuid4())
        self.assertEqual(outstanding(d),Decimal("100"))
        self.assertEqual(summary(self.club,self.year)["balance"],0)
        with self.assertRaises(ValidationError):reverse(self.club,self.user,e,uuid.uuid4())
    def test_tenant_closed_idempotent(self):
        with self.assertRaises(ValidationError):self.entry(account=self.foreign)
        key=uuid.uuid4();self.entry(request_id=key)
        with self.assertRaises(ValidationError):self.entry(request_id=key)
        Year.objects.create(club=self.club,year=self.year,closed_at=timezone.now())
        with self.assertRaises(ValidationError):self.entry()
    def test_tariff_selection(self):
        alternate=Tariff.objects.create(club=self.club,name="Reduced",amount=Decimal("50"),applies_to_all=False)
        Assignment.objects.create(club=self.club,member=self.member,tariff=alternate,starts=date(2020,1,1),reduction=Decimal("10"),reason="Test")
        self.assertEqual(planned_demands(self.club,self.year,self.tariff),[])
        self.assertEqual(planned_demands(self.club,self.year,alternate)[0][3],Decimal("40"))
    def test_report_and_views(self):
        self.entry()
        for path in ("/","/finanzen/","/finanzen/beitraege/","/verwaltung/accounts/","/dokumente/","/finanzen/buchen/","/finanzen/bericht/csv/","/finanzen/bericht/pdf/","/integrationen/"):
            r=self.client.get(path)
            self.assertEqual(r.status_code,200,path)
            if path.endswith("pdf/"):self.assertTrue(r.content.startswith(b"%PDF-"))
        r=self.client.post(f"/finanzen/jahr/{self.year}/bericht/")
        self.assertEqual(r.status_code,302);self.assertEqual(Report.objects.count(),1)
        self.assertTrue(document_path(Report.objects.first().document).exists())
    def test_private_docs_and_auditor(self):
        d=store_document(self.club,SimpleUploadedFile("receipt.pdf",b"%PDF-1.7\n"),"receipt")
        self.assertEqual(self.client.get(f"/dokumente/{d.pk}/datei/").status_code,200)
        self.access.role="auditor";self.access.save()
        self.assertEqual(self.client.get("/finanzen/").status_code,200)
        self.assertEqual(self.client.get("/finanzen/buchen/").status_code,404)
        self.assertEqual(self.client.get("/mitglieder/").status_code,404)
        self.assertEqual(self.client.get("/protokolle/").status_code,404)
        other_doc=store_document(self.other,SimpleUploadedFile("x.pdf",b"%PDF-1.7\n"),"x")
        self.assertEqual(self.client.get(f"/dokumente/{other_doc.pk}/datei/").status_code,404)
    def test_api_proposal_requires_confirmation(self):
        raw="test-only-token"
        t=Token.objects.create(club=self.club,user=self.user,digest=hashlib.sha256(raw.encode()).hexdigest(),label="test",write=True,expires=timezone.now()+timedelta(days=1))
        headers={"HTTP_AUTHORIZATION":"Bearer "+raw}
        self.assertEqual(self.client.get("/api/v1/accounts/").status_code,401)
        self.assertEqual(len(self.client.get("/api/v1/accounts/",**headers).json()["accounts"]),1)
        data={"kind":"expense","account":str(self.account.pk),"amount":"12.50","date":timezone.localdate().isoformat(),"text":"test","method":"cash","request_id":str(uuid.uuid4())}
        r=self.client.post("/api/v1/proposals/",data,content_type="application/json",**headers)
        self.assertEqual(r.status_code,201,r.content);self.assertEqual(Entry.objects.count(),0)
        path=r.json()["confirmation_path"]
        self.assertEqual(self.client.post("/api/v1/proposals/",data,content_type="application/json",**headers).status_code,200)
        self.assertEqual(self.client.get(path).status_code,200)
        self.assertEqual(self.client.post(path,{"action":"approve"}).status_code,302)
        self.assertEqual(Entry.objects.count(),1)
        self.client.post(path,{"action":"approve"})
        self.assertEqual(Entry.objects.count(),1)
        t.revoked=True;t.save()
        self.assertEqual(self.client.get("/api/v1/accounts/",**headers).status_code,401)
    def test_ical_and_dashboard(self):
        self.assertEqual(self.client.get("/termine/kalender.ics").status_code,200)
        self.client.post("/dashboard/anpassen/",{"widgets":["finance"]})
        self.assertEqual(Preferences.objects.get().widgets,["finance"])
    def test_recurring_and_reimbursement(self):
        day=timezone.localdate()
        r=Recurrence.objects.create(club=self.club,name="Rent",account=self.account,amount=Decimal("10"),next_date=day)
        url=f"/finanzen/wiederkehrend/{r.pk}/buchen/"
        self.client.post(url);self.client.post(url)
        self.assertEqual(Entry.objects.count(),1)
        r.refresh_from_db();self.assertGreater(r.next_date,day)
        doc=store_document(self.club,SimpleUploadedFile("receipt.pdf",b"%PDF-1.7\n"),"receipt")
        refund=Reimbursement.objects.create(club=self.club,member=self.member,description="Transit",amount=Decimal("5"),document=doc)
        url=f"/finanzen/auslage/{refund.pk}/"
        self.client.post(url,{"action":"pay","account":self.account.pk})
        self.assertEqual(Entry.objects.count(),1)
        self.client.post(url,{"action":"approve"})
        self.client.post(url,{"action":"pay","account":self.account.pk})
        self.client.post(url,{"action":"pay","account":self.account.pk})
        self.assertEqual(Entry.objects.count(),2)
        self.assertEqual(summary(self.club,self.year)["expense"],Decimal("15"))
    def test_budget_and_transfer(self):
        category=Category.objects.create(club=self.club,name="Event")
        a=Account.objects.create(club=self.club,name="Cash 2")
        self.entry(kind="opening",amount=Decimal("100"))
        self.entry(kind="transfer",target=a,amount=Decimal("20"))
        self.entry(kind="expense",category=category,amount=Decimal("5"))
        Budget.objects.create(club=self.club,year=self.year,name="Plan",amount=Decimal("50"),category=category)
        self.assertEqual(summary(self.club,self.year)["balance"],Decimal("95"))
        r=self.client.get("/finanzen/");self.assertEqual(r.context["budgets"][0]["remaining"],Decimal("45"))
    @override_settings(REDUX_WEBHOOK_URL="https://example.invalid/hooks",REDUX_WEBHOOK_SECRET="x"*32,REDUX_AUTO_REPORT=False)
    def test_webhook_signing_and_worker(self):
        import hmac
        from unittest.mock import patch
        from django.core.management import call_command
        e=self.entry()
        with patch("ledger.management.commands.redux_worker.outbound",return_value=b"ok") as send:
            call_command("redux_worker")
            call_command("redux_worker")
            self.assertEqual(send.call_count,1)
            url,body,headers=send.call_args.args
            self.assertEqual(headers["X-Redux-Signature"],"sha256="+hmac.new(b"x"*32,body,hashlib.sha256).hexdigest())
            self.assertIsNotNone(Outbox.objects.get(object_id=e.pk).sent_at)
    @override_settings(REDUX_PAPERLESS_URL="https://paperless.example.invalid",REDUX_PAPERLESS_TOKEN="fixture")
    def test_paperless_async_reference(self):
        from unittest.mock import patch
        doc=store_document(self.club,SimpleUploadedFile("receipt.pdf",b"%PDF-1.7\n"),"receipt")
        reference=uuid.uuid4()
        with patch("ledger.integration.outbound",return_value=('"' + str(reference) + '"').encode()) as upload:
            self.client.post(f"/dokumente/{doc.pk}/paperless/")
            self.client.post(f"/dokumente/{doc.pk}/paperless/")
            self.assertEqual(upload.call_count,1)
        doc.refresh_from_db();self.assertEqual(doc.paperless_ref,str(reference))
    def test_inventory_and_custom_fields(self):
        self.access.role="board";self.access.save()
        self.assertEqual(self.client.post("/verwaltung/inventory/",{"name":"Tent","number":"1","condition":"good","active":True,"cost":"0"}).status_code,302)
        item=Inventory.objects.get(club=self.club)
        payload={"item":str(item.pk),"member":str(self.member.pk),"starts":timezone.localdate().isoformat()}
        self.assertEqual(self.client.post("/verwaltung/loans/",payload).status_code,302)
        self.assertEqual(self.client.post("/verwaltung/loans/",payload).status_code,200)
        field=CustomField.objects.create(club=self.club,name="Test field")
        CustomValue.objects.create(club=self.club,field=field,member=self.member,value="Visible value")
        self.assertContains(self.client.get(f"/mitglieder/{self.member.pk}/"),"Visible value")
    def test_english_catalog_and_tariff_overlap(self):
        from django.utils.translation import override,gettext
        with override("en-us"):
            self.assertEqual(gettext("Buchungsvorschlag bestätigen"),"Confirm transaction proposal")
        self.demand()
        other=Tariff.objects.create(club=self.club,name="Monthly",amount=Decimal("10"),months=1,applies_to_all=False)
        Assignment.objects.create(club=self.club,member=self.member,tariff=other,starts=date(2020,1,1))
        self.assertEqual(planned_demands(self.club,self.year,other),[])
