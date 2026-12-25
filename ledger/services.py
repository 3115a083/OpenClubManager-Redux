"""Transactional financial operations shared by web, integrations and workers."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
import hashlib
import io
import os
from pathlib import Path
import tempfile
import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from club.models import Club, Audit, Member
from .models import *

ZERO = Decimal("0.00")
def lock(club):
    Club.objects.select_for_update().get(pk=club.pk)

def validate_year(year):
    if not 1900 <= year <= 2200:
        raise ValidationError(_("Ungültiges Jahr."))

def finance_open(club, day):
    validate_year(day.year)
    if Year.objects.filter(club=club, year=day.year, closed_at__isnull=False).exists():
        raise ValidationError(_("Dieses Geschäftsjahr ist abgeschlossen."))

def log(club,user,action,obj):
    Audit.objects.create(club=club,actor=user,action=action,object_type=type(obj).__name__,object_id=str(obj.pk))
    if settings.REDUX_WEBHOOK_URL:
        Outbox.objects.create(club=club,topic=action,object_id=obj.pk if isinstance(obj.pk,uuid.UUID) else club.pk)

def scope(club, obj):
    if obj is not None and obj.club_id != club.pk:
        raise ValidationError(_("Ungültiger Vereinsbezug."))

def paid(demand):
    total=ZERO
    for a in demand.allocations.select_related("entry"):
        e=a.entry
        sign=-1 if e.kind=="refund" else 1
        if e.reversal_of_id: sign=-sign
        total += a.amount*sign
    return total

def outstanding(demand):
    return demand.amount-paid(demand)

@transaction.atomic
def book(club,user,*,request_id,kind,account,amount,date,text,method="transfer",target=None,category=None,project=None,document=None,allocations=()):
    lock(club)
    if Entry.objects.filter(club=club,request_id=request_id).exists():
        raise ValidationError(_("Diese Buchungs-ID wurde bereits verwendet."))
    finance_open(club,date)
    if date>timezone.localdate():
        raise ValidationError(_("Buchungsdatum darf nicht in der Zukunft liegen."))
    if kind not in dict(Entry.KINDS) or method not in dict(Entry.METHODS):
        raise ValidationError(_("Ungültige Buchungsart."))
    if not amount.is_finite() or amount<=ZERO or amount!=amount.quantize(Decimal("0.01")):
        raise ValidationError(_("Betrag muss positiv sein und höchstens zwei Nachkommastellen haben."))
    for obj in (account,target,category,project,document): scope(club,obj)
    if not account.active or target and not target.active:
        raise ValidationError(_("Konto inaktiv."))
    if document and not document.financial:
        raise ValidationError(_("Beleg muss als Finanzbeleg abgelegt sein."))
    if (kind=="transfer") != bool(target) or target and target.pk==account.pk:
        raise ValidationError(_("Zielkonto bei Umbuchung erforderlich und muss abweichen."))
    if kind=="opening" and Entry.objects.filter(club=club,account=account,kind="opening").exists():
        raise ValidationError(_("Anfangsbestand bereits erfasst."))
    if allocations and kind not in ("payment","refund"):
        raise ValidationError(_("Nur Beitragszahlungen und Rückerstattungen können Forderungen zugeordnet werden."))
    total=ZERO; seen=set()
    for demand,n in allocations:
        scope(club,demand)
        if demand.pk in seen or not n.is_finite() or n<=ZERO or n!=n.quantize(Decimal("0.01")): raise ValidationError(_("Ungültige Zuordnung."))
        seen.add(demand.pk);total+=n
        limit=outstanding(demand) if kind=="payment" else paid(demand)
        if n>limit: raise ValidationError(_("Zuordnung übersteigt den verfügbaren Betrag."))
    if total>amount or kind=="refund" and total!=amount:
        raise ValidationError(_("Summe der Zuordnungen ist ungültig."))
    e=Entry(club=club,actor=user,kind=kind,account=account,target=target,amount=amount,date=date,text=text,method=method,category=category,project=project,document=document,request_id=request_id)
    e.full_clean();e.save()
    Allocation.objects.bulk_create([Allocation(club=club,entry=e,demand=d,amount=n) for d,n in allocations])
    log(club,user,"entry.created",e)
    return e

@transaction.atomic
def reverse(club,user,entry,request_id):
    lock(club);scope(club,entry)
    entry=Entry.objects.select_for_update().get(pk=entry.pk,club=club)
    if entry.reversal_of_id or Entry.objects.filter(reversal_of=entry).exists():
        raise ValidationError(_("Buchung bereits storniert oder Gegenbuchung."))
    finance_open(club,entry.date)
    for a in entry.allocations.select_related("demand"):
        updated=paid(a.demand)+a.amount*(1 if entry.kind=="refund" else -1)
        if not ZERO<=updated<=a.demand.amount: raise ValidationError(_("Storno würde falschen Beitragssaldo erzeugen."))
    e=Entry(club=club,actor=user,kind=entry.kind,account=entry.account,target=entry.target,amount=entry.amount,date=entry.date,text="Storno: "+entry.text[:232],method=entry.method,category=entry.category,project=entry.project,document=entry.document,reversal_of=entry,request_id=request_id)
    e.full_clean();e.save()
    Allocation.objects.bulk_create([Allocation(club=club,entry=e,demand=a.demand,amount=a.amount) for a in entry.allocations.all()])
    log(club,user,"entry.reversed",e);return e

def period_rows(club,year):
    validate_year(year)
    return Entry.objects.filter(club=club,date__year=year).select_related("account","target","category","project","document")

def amount_sign(e):
    return -e.amount if e.reversal_of_id else e.amount

def impact(e):
    n=amount_sign(e)
    if e.kind=="transfer": return [(e.account_id,-n),(e.target_id,n)]
    return [(e.account_id,-n if e.kind in ("expense","refund") else n)]

def summary(club,year):
    validate_year(year)
    accounts={a.pk:{"name":a.name,"opening":ZERO,"closing":ZERO} for a in Account.objects.filter(club=club)}
    income=expense=ZERO
    cats={};projects={}
    for e in Entry.objects.filter(club=club,date__year__lte=year).select_related("category","project"):
        for key,n in impact(e):
            if key not in accounts: continue
            accounts[key]["closing"]+=n
            if e.date.year<year or e.kind=="opening": accounts[key]["opening"]+=n
        if e.date.year!=year or e.kind in ("opening","transfer"): continue
        n=amount_sign(e)
        if e.kind in ("expense","refund"): expense+=n; signed=-n
        else: income+=n; signed=n
        for sums,key in ((cats,e.category.name if e.category else _("Ohne Kategorie")),(projects,e.project.name if e.project else _("Ohne Projekt"))):
            key=str(key);sums[key]=sums.get(key,ZERO)+signed
    ds=[{"demand":d,"open":outstanding(d)} for d in Demand.objects.filter(club=club,period__year=year).select_related("member","tariff").prefetch_related("allocations__entry")]
    return {"accounts":list(accounts.values()),"income":income,"expense":expense,"balance":sum((a["closing"] for a in accounts.values()),ZERO),"open":sum((max(ZERO,d["open"]) for d in ds),ZERO),"demands":ds,"categories":cats,"projects":projects}

def add_months(day,n):
    m=day.month-1+n; y=day.year+m//12; m=m%12+1
    return date(y,m,min(day.day,monthrange(y,m)[1]))

def planned_demands(club,year,tariff):
    validate_year(year);scope(club,tariff)
    rows=[]
    for member in Member.objects.filter(club=club,status="active"):
        assignments=list(Assignment.objects.filter(club=club,member=member).select_related("tariff").order_by("-starts"))
        existing=list(Demand.objects.filter(club=club,member=member,period__year=year).select_related("tariff"))
        for month in range(1,13,tariff.months):
            period=date(year,month,1);due=period.replace(day=tariff.due_day)
            if member.joined>add_months(period,tariff.months) or member.joined==add_months(period,tariff.months): continue
            ass=next((a for a in assignments if a.tariff.active and a.starts<=due and (not a.ends or a.ends>=due)),None)
            if ass and ass.tariff_id!=tariff.pk:continue
            if not ass and not tariff.applies_to_all:continue
            amount=ZERO if ass and ass.exempt else max(ZERO,tariff.amount-(ass.reduction if ass else ZERO))
            if not any(d.period<add_months(period,tariff.months) and period<add_months(d.period,d.tariff.months) for d in existing):
                rows.append((member,period,due,amount))
    return rows

@transaction.atomic
def generate(club,user,year,tariff,expected):
    lock(club);finance_open(club,date(year,1,1))
    tariff=Tariff.objects.get(pk=tariff.pk,club=club,active=True)
    rows=planned_demands(club,year,tariff)
    if fingerprint(rows)!=expected: raise ValidationError(_("Vorschau hat sich geändert. Bitte erneut prüfen."))
    Demand.objects.bulk_create([Demand(club=club,member=m,tariff=tariff,period=p,due=d,amount=a) for m,p,d,a in rows])
    log(club,user,"contributions.generated",tariff)
    return len(rows)

def fingerprint(rows):
    return hashlib.sha256("|".join(f"{m.pk}:{p}:{d}:{a}" for m,p,d,a in sorted(rows,key=lambda x:(str(x[0].pk),x[1]))).encode()).hexdigest()

def store_document(club,upload,title,financial=True,category=""):
    from PIL import Image
    if not 0<upload.size<=settings.REDUX_UPLOAD_LIMIT:
        raise ValidationError(_("Ungültige Dateigröße."))
    data=upload.read(settings.REDUX_UPLOAD_LIMIT+1)
    if len(data)>settings.REDUX_UPLOAD_LIMIT: raise ValidationError(_("Datei zu groß."))
    if data.startswith(b"%PDF-"):
        # Original PDF is served only as attachment. No browser inline execution.
        mime="application/pdf";ext=".pdf"
    else:
        try:
            with Image.open(io.BytesIO(data),formats=["JPEG","PNG"]) as im:
                if im.format not in ("JPEG","PNG") or im.width*im.height>20000000: raise ValueError()
                im.verify();mime="image/jpeg" if im.format=="JPEG" else "image/png";ext=".jpg" if im.format=="JPEG" else ".png"
        except (OSError,ValueError,Image.DecompressionBombError): raise ValidationError(_("Nur PDF, JPEG oder PNG erlaubt."))
    root=Path(settings.REDUX_RECEIPT_ROOT).resolve(); folder=root/str(club.pk);folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    if folder.is_symlink() or folder.resolve().parent!=root:raise ValidationError(_("Ungültiger Speicherpfad."))
    key=str(club.pk)+"/"+uuid.uuid4().hex+ext
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as handle:
            tmp=Path(handle.name);handle.write(data);handle.flush();os.fsync(handle.fileno())
        dest=root/key;os.replace(tmp,dest);tmp=None
        try:
            return Document.objects.create(club=club,title=title,filename=Path(upload.name).name[:255],storage_key=key,size=len(data),mime=mime,sha256=hashlib.sha256(data).hexdigest(),financial=financial,category=category)
        except Exception:
            dest.unlink(missing_ok=True);raise
    finally:
        if tmp:tmp.unlink(missing_ok=True)

def document_path(doc):
    root=Path(settings.REDUX_RECEIPT_ROOT).resolve();p=root/doc.storage_key
    if p.parent.name!=str(doc.club_id) or p.parent.is_symlink() or p.is_symlink() or not p.resolve().is_relative_to(root) or not p.is_file(): raise ValidationError(_("Belegdatei fehlt oder ist ungültig."))
    return p
