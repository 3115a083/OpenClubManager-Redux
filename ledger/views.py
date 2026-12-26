import csv
import hashlib
import io
import secrets
import uuid
from datetime import date,timedelta
from decimal import Decimal
from functools import wraps
from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError,transaction
from django.http import Http404,HttpResponse,FileResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _,gettext_lazy as L
from django.views.decorators.http import require_POST,require_http_methods
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils.html import format_html,format_html_join
from django.core.paginator import Paginator
from club.models import Access,Club,Member,Event
from club.permissions import FINANCE,MANAGERS,scoped
from club.views import club_required
from club.pdf import render_pdf
from .models import *
from .forms import *
from .services import *

READ_FIN=FINANCE|{"auditor"}
ORG=MANAGERS
def allowed(request,roles):
    if request.role not in roles:raise Http404

def financial(view):
    @club_required
    @wraps(view)
    def f(request,*args,**kw):
        allowed(request,READ_FIN);return view(request,*args,**kw)
    return f

def year_from(request):
    try:
        year=int(request.GET.get("year",timezone.localdate().year));validate_year(year);return year
    except (ValueError,ValidationError):raise Http404

def context(request,**kw):
    return {"active":"redux_finance","can_post":request.role in FINANCE,**kw}

def error(form,exc):
    form.add_error(None,exc if isinstance(exc,ValidationError) else _("Eintrag konnte nicht gespeichert werden. Prüfe die Eingaben."))

@financial
def home(request):
    year=year_from(request); s=summary(request.club,year)
    budgets=[]
    for b in Budget.objects.filter(club=request.club,year=year).select_related("category","project"):
        qs=period_rows(request.club,year).filter(kind__in=["expense","refund"])
        if b.category_id:qs=qs.filter(category=b.category)
        if b.project_id:qs=qs.filter(project=b.project)
        spent=sum((amount_sign(e) for e in qs),ZERO)
        budgets.append({"budget":b,"spent":spent,"remaining":b.amount-spent})
    entries=Paginator(period_rows(request.club,year),40).get_page(request.GET.get("page"))
    return render(request,"ledger/home.html",context(request,title=_("Finanzen"),year=year,s=s,accounts=Account.objects.filter(club=request.club,active=True),budgets=budgets,entries=entries,closed=Year.objects.filter(club=request.club,year=year,closed_at__isnull=False).exists(),recurrences=Recurrence.objects.filter(club=request.club,active=True,next_date__lte=timezone.localdate()),reimbursements=Reimbursement.objects.filter(club=request.club,paid_entry__isnull=True).select_related("member"),reports=Report.objects.filter(club=request.club,year=year).select_related("document")))

@financial
def contributions(request):
    year=year_from(request);s=summary(request.club,year)
    return render(request,"ledger/contributions.html",context(request,title=_("Beiträge"),year=year,s=s,active="redux_dues"))

@financial
@require_http_methods(["GET","POST"])
def generate_view(request):
    allowed(request,FINANCE)
    form=GenerateForm(request.POST if request.method=="POST" else None,club=request.club)
    rows=None;finger=""
    if form.is_valid():
        tariff=form.cleaned_data["tariff"];year=form.cleaned_data["year"]
        rows=planned_demands(request.club,year,tariff);finger=fingerprint(rows)
        if request.POST.get("confirm")=="yes":
            try:
                n=generate(request.club,request.user,year,tariff,request.POST.get("fingerprint",""))
                messages.success(request,_("%(n)s Beiträge erzeugt.")%{"n":n});return redirect("redux_dues")
            except ValidationError as exc:error(form,exc)
    return render(request,"ledger/generate.html",context(request,title=_("Beiträge erzeugen"),form=form,rows=rows,fingerprint=finger))

@financial
def booking(request):
    allowed(request,FINANCE)
    initial={"kind":"payment","date":timezone.localdate(),"request_id":uuid.uuid4()} if request.GET.get("demand") else {"date":timezone.localdate(),"request_id":uuid.uuid4()}
    if request.GET.get("kind") in ("expense", "income") and not request.GET.get("demand"):
        initial["kind"] = request.GET["kind"]
    if request.GET.get("demand"):
        d=get_object_or_404(Demand,club=request.club,pk=request.GET["demand"]);initial.update(demands=[d.pk],amount=outstanding(d),text=str(d))
    form=BookingForm(request.POST if request.method=="POST" else None,club=request.club,initial=initial)
    if form.is_valid():
        try:
            with transaction.atomic():
                # Allocation amounts are computed under the same club lock as booking.
                lock(request.club);book(request.club,request.user,**form.payload())
            messages.success(request,_("Buchung gespeichert."));return redirect("redux_finance")
        except (ValidationError,IntegrityError) as exc:error(form,exc)
    return render(request,"ledger/form.html",context(request,title=_("Buchung erfassen"),form=form,back="redux_finance"))

@financial
@require_POST
def reverse_view(request,pk):
    allowed(request,FINANCE);obj=get_object_or_404(Entry,club=request.club,pk=pk)
    try:reverse(request.club,request.user,obj,uuid.uuid4());messages.success(request,_("Gegenbuchung erstellt."))
    except (ValidationError,IntegrityError) as exc:messages.error(request,str(exc))
    return redirect("redux_finance")

RESOURCES={
 "accounts":(Account,L("Konten und Kassen"),["name","active"],READ_FIN,FINANCE),
 "categories":(Category,L("Kategorien"),["name","active"],READ_FIN,FINANCE),
 "projects":(Project,L("Projekte und Veranstaltungen"),["name","event","description","active"],READ_FIN,FINANCE),
 "tariffs":(Tariff,L("Beitragsarten"),["name","amount","months","due_day","applies_to_all","active"],READ_FIN,FINANCE),
 "assignments":(Assignment,L("Beitragsermäßigungen und Befreiungen"),["member","tariff","starts","ends","reduction","exempt","reason"],READ_FIN,FINANCE),
 "budgets":(Budget,L("Budgets"),["year","name","amount","category","project"],READ_FIN,FINANCE),
 "recurrences":(Recurrence,L("Wiederkehrende Ausgaben"),["name","account","category","project","amount","next_date","months","active"],READ_FIN,FINANCE),
 "reimbursements":(Reimbursement,L("Auslagenerstattung"),["member","description","amount","document"],READ_FIN,FINANCE),
 "inventory":(Inventory,L("Inventar"),["name","number","condition","acquired","cost","location","active"],ORG,ORG),
 "loans":(Loan,L("Leihgaben"),["item","member","starts","due","returned"],ORG,ORG),
 "resolutions":(Resolution,L("Beschlüsse"),["minutes","title","text","status"],ORG,ORG),
 "fields":(CustomField,L("Eigene Mitgliedsfelder"),["name","active"],ORG,ORG),
 "values":(CustomValue,L("Mitgliedsfeldwerte"),["field","member","value"],ORG,ORG),
}
@club_required
def resource(request,key,pk=None):
    if key not in RESOURCES:raise Http404
    model,title,fields,readers,writers=RESOURCES[key];allowed(request,readers)
    writable=request.role in writers
    if pk or request.method=="POST" or request.GET.get("new")=="1":
        allowed(request,writers)
        obj=get_object_or_404(model,club=request.club,pk=pk) if pk else model(club=request.club)
        if isinstance(obj,Reimbursement) and obj.approved_at:raise Http404
        if isinstance(obj,Resolution) and pk and obj.status=="approved":raise Http404
        Form=forms.modelform_factory(model,form=ReduxModelForm,fields=fields)
        form=Form(request.POST if request.method=="POST" else None,instance=obj,request=request)
        if form.is_valid():
            try:
                with transaction.atomic():
                    lock(request.club);saved=form.save(commit=False)
                    for name in fields:
                        val=form.cleaned_data.get(name)
                        if hasattr(val,"club_id"):scope(request.club,val)
                    if isinstance(saved,Tariff) and pk and Demand.objects.filter(club=request.club,tariff_id=pk).exists():
                        original=Tariff.objects.get(pk=pk,club=request.club)
                        if original.months!=saved.months:raise ValidationError(_("Das Intervall eines verwendeten Tarifs kann nicht geändert werden."))
                    if isinstance(saved,Assignment):
                        qs=Assignment.objects.filter(club=request.club,member=saved.member).exclude(pk=saved.pk)
                        from django.db.models import Q
                        if saved.ends:qs=qs.filter(starts__lte=saved.ends)
                        if qs.filter(Q(ends__isnull=True)|Q(ends__gte=saved.starts)).exists():raise ValidationError(_("Beitragszuweisungen dürfen sich nicht überschneiden."))
                    if isinstance(saved,Reimbursement) and not saved.document.financial:raise ValidationError(_("Finanzbeleg erforderlich."))
                    if isinstance(saved,Loan) and saved.returned and saved.returned>timezone.localdate():raise ValidationError(_("Rückgabedatum liegt in der Zukunft."))
                    saved.full_clean();saved.save();log(request.club,request.user,key+".saved",saved)
                messages.success(request,_("Gespeichert."));return redirect("redux_resource",key=key)
            except (ValidationError,IntegrityError) as exc:error(form,exc)
        return render(request,"ledger/form.html",{"title":title,"form":form,"back_key":key})
    objects=Paginator(model.objects.filter(club=request.club).order_by("-created_at"),40).get_page(request.GET.get("page"))
    rows=[]
    for o in objects:
        values=[]
        for name in fields:
            v=getattr(o,name);display=getattr(o,"get_"+name+"_display",None)
            if display:v=display()
            elif isinstance(v,bool):v=_("Ja") if v else _("Nein")
            values.append(v)
        rows.append({"obj":o,"values":values})
    labels=[model._meta.get_field(n).verbose_name for n in fields]
    return render(request,"ledger/resources.html",{"title":title,"key":key,"rows":rows,"page":objects,"labels":labels,"writable":writable})

@club_required
def documents(request):
    allowed(request,ORG|READ_FIN)
    form=DocumentForm(request.POST if request.method=="POST" else None,request.FILES if request.method=="POST" else None, initial={"financial": request.role in FINANCE})
    if request.method=="POST":
        allowed(request,ORG|FINANCE)
        if form.is_valid():
            data=form.cleaned_data
            if data["financial"] and request.role not in FINANCE:raise Http404
            try:
                d=store_document(request.club,data["file"],data["title"],data["financial"],data["category"])
                log(request.club,request.user,"document.created",d);messages.success(request,_("Datei gespeichert."));return redirect("redux_documents")
            except (ValidationError,OSError) as exc:error(form,exc)
    qs=Document.objects.filter(club=request.club)
    if request.role not in READ_FIN:qs=qs.filter(financial=False)
    if request.role=="auditor" or request.role not in ORG:qs=qs.filter(financial=True)
    page=Paginator(qs,40).get_page(request.GET.get("page"))
    return render(request,"ledger/documents.html",{"title":_("Dokumente"),"page":page,"form":form,"writable":request.role in ORG|FINANCE,"paperless_enabled":bool(settings.REDUX_PAPERLESS_URL and settings.REDUX_PAPERLESS_TOKEN),"active":"redux_documents"})

def document_access(request,pk):
    d=get_object_or_404(Document,club=request.club,pk=pk)
    allowed(request,READ_FIN if d.financial else ORG)
    return d

@club_required
def download(request,pk):
    doc=document_access(request,pk)
    try:p=document_path(doc)
    except ValidationError:raise Http404
    return FileResponse(p.open("rb"),content_type=doc.mime,as_attachment=True,filename=doc.filename)

@financial
@require_POST
def close_year(request,year):
    allowed(request,FINANCE);validate_year(year)
    if year>=timezone.localdate().year:
        messages.error(request,_("Nur vergangene Jahre können abgeschlossen werden."));return redirect("redux_finance")
    with transaction.atomic():
        lock(request.club);obj,_created=Year.objects.get_or_create(club=request.club,year=year)
        if not obj.closed_at:
            obj.closed_at=timezone.now();obj.closed_by=request.user;obj.save();log(request.club,request.user,"year.closed",obj)
    return redirect("redux_finance")

def safe_cell(value):
    s=str(value)
    return "'"+s if s.startswith(("=","+","-","@","\t","\r")) else s

def report_pdf(club,year):
    s=summary(club,year)
    logo=getattr(club,"logo",None)
    title=f"{club.name} · {_('Jahresbericht')} {year}"
    rows=[(_("Einnahmen"),s["income"]),(_("Ausgaben"),s["expense"]),(_("Endbestand"),s["balance"]),(_("Offene Beiträge"),s["open"])]
    body=format_html("<h1>{}</h1>{}<h2>{}</h2>{}<h2>{}</h2>{}",title,
       format_html('<img src="{}" width="72">','logo.png') if logo else "",
       _("Übersicht"),format_html_join("", "<p>{}: {} EUR</p>",rows),
       _("Konten"),format_html_join("","<p>{}: {} → {} EUR</p>",((a["name"],a["opening"],a["closing"]) for a in s["accounts"])))
    body+=format_html("<h2>{}</h2>{}<h2>{}</h2>{}",_("Kategorien"),format_html_join("","<p>{}: {} EUR</p>",s["categories"].items()),_("Projekte"),format_html_join("","<p>{}: {} EUR</p>",s["projects"].items()))
    body+=format_html("<h2>{}</h2>{}",_("Buchungen"),format_html_join("","<p>{} · {} · {} · {} EUR</p>",((e.date,e.get_kind_display(),e.text,amount_sign(e)) for e in period_rows(club,year))))
    return render_pdf([(str(body),bytes(logo.image) if logo else None,None)],title)

@financial
@transaction.atomic
def report(request,format):
    lock(request.club)
    year=year_from(request)
    if format=="pdf":
        r=HttpResponse(report_pdf(request.club,year),content_type="application/pdf")
    elif format=="csv":
        r=HttpResponse(content_type="text/csv; charset=utf-8");r.write("\ufeff");w=csv.writer(r,delimiter=";")
        s=summary(request.club,year)
        w.writerow([_("Konto"),_("Anfangsbestand"),_("Endbestand")])
        for a in s["accounts"]:w.writerow([safe_cell(a["name"]),a["opening"],a["closing"]])
        w.writerow([_("Datum"),_("Art"),_("Konto"),_("Zielkonto"),_("Beschreibung"),_("Betrag"),_("Kategorie"),_("Projekt"),_("Beleg-ID")])
        for e in period_rows(request.club,year):
            w.writerow([e.date,e.get_kind_display(),safe_cell(e.account.name),safe_cell(e.target.name if e.target else ""),safe_cell(e.text),amount_sign(e),safe_cell(e.category or ""),safe_cell(e.project or ""),e.document_id or ""])
    else:raise Http404
    r["Content-Disposition"]=f'attachment; filename="jahresbericht-{year}.{format}"';return r

@financial
@require_POST
def archive_report(request,year):
    allowed(request,FINANCE);validate_year(year)
    build_report(request.club,year)
    return redirect("redux_finance")

@transaction.atomic
def build_report(club,year):
    lock(club)
    data=report_pdf(club,year)
    d=store_document(club,SimpleUploadedFile(f"jahresbericht-{year}.pdf",data,content_type="application/pdf"),f"Jahresbericht {year}",True,"Jahresbericht")
    return Report.objects.create(club=club,year=year,document=d)

@financial
@require_POST
def recurring(request,pk):
    allowed(request,FINANCE)
    try:
        with transaction.atomic():
            lock(request.club);r=get_object_or_404(Recurrence,pk=pk,club=request.club,active=True)
            if r.next_date>timezone.localdate():raise ValidationError(_("Noch nicht fällig."))
            book(request.club,request.user,request_id=uuid.uuid5(r.pk,str(r.next_date)),kind="expense",account=r.account,category=r.category,project=r.project,amount=r.amount,date=r.next_date,text=r.name)
            r.next_date=add_months(r.next_date,r.months);r.save(update_fields=["next_date","updated_at"])
        messages.success(request,_("Wiederkehrende Ausgabe gebucht."))
    except (ValidationError,IntegrityError) as exc:messages.error(request,str(exc))
    return redirect("redux_finance")

@financial
@require_POST
def reimburse(request,pk):
    allowed(request,FINANCE)
    try:
        with transaction.atomic():
            lock(request.club);r=get_object_or_404(Reimbursement,club=request.club,pk=pk)
            if r.paid_entry_id:raise ValidationError(_("Bereits erstattet."))
            if request.POST.get("action")=="approve":
                r.approved_at=timezone.now();r.save(update_fields=["approved_at","updated_at"]);log(request.club,request.user,"reimbursement.approved",r)
            elif request.POST.get("action")=="pay" and r.approved_at:
                a=get_object_or_404(Account,club=request.club,pk=request.POST.get("account"),active=True)
                r.paid_entry=book(request.club,request.user,request_id=uuid.uuid5(r.pk,"reimburse"),kind="expense",account=a,amount=r.amount,date=timezone.localdate(),text=r.description,document=r.document);r.save(update_fields=["paid_entry","updated_at"])
            else:raise ValidationError(_("Erstattung zuerst freigeben."))
    except (ValidationError,IntegrityError) as exc:messages.error(request,str(exc))
    return redirect("redux_finance")

@financial
@require_POST
def reminder(request,pk):
    allowed(request,FINANCE)
    d=get_object_or_404(Demand,club=request.club,pk=pk)
    if not settings.REDUX_SMTP or not d.member.email or outstanding(d)<=ZERO:
        messages.error(request,_("SMTP, Empfänger oder offener Betrag fehlt."));return redirect("redux_dues")
    from django.core.mail import send_mail
    try:
        send_mail(_("Offener Mitgliedsbeitrag"),f"{request.club.name}: {outstanding(d)} EUR · {d.due}",settings.DEFAULT_FROM_EMAIL,[d.member.email],fail_silently=False)
        log(request.club,request.user,"contribution.reminder",d);messages.success(request,_("Erinnerung gesendet."))
    except Exception:messages.error(request,_("Versand fehlgeschlagen."))
    return redirect("redux_dues")

@club_required
def calendar_export(request):
    # RFC5545 line escaping; no private data beyond the user's existing event view.
    def esc(s):return str(s).replace("\\","\\\\").replace("\n","\\n").replace("\r","").replace(";","\\;").replace(",","\\,")
    from datetime import timezone as tz
    def dt(d):return d.astimezone(tz.utc).strftime("%Y%m%dT%H%M%SZ")
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//OpenClubManager Redux//Calendar//EN","CALSCALE:GREGORIAN"]
    for e in scoped(request,"termine")[:5000]:
        lines+=["BEGIN:VEVENT",f"UID:{e.pk}@redux",f"DTSTAMP:{dt(e.updated_at)}",f"DTSTART:{dt(e.starts)}",f"DTEND:{dt(e.ends)}",f"SUMMARY:{esc(e.title)}",f"LOCATION:{esc(e.location)}","END:VEVENT"]
    lines.append("END:VCALENDAR")
    r=HttpResponse("\r\n".join(lines)+"\r\n",content_type="text/calendar; charset=utf-8");r["Content-Disposition"]='attachment; filename="verein.ics"';return r

@club_required
def preferences(request):
    from club.modules import hidden_modules
    all_choices=[("members",_("Mitglieder")),("events",_("Termine")),("tasks",_("Aufgaben")),("finance",_("Finanzen")),("news",_("Vereinsnews"))]
    instance,_created=Preferences.objects.get_or_create(club=request.club,user=request.user,defaults={"widgets":[x[0] for x in all_choices]})
    choices=[(key,label) for key,label in all_choices if key not in hidden_modules(request.club) and (key != "finance" or request.role in FINANCE)]
    visible={key for key,label in choices}
    class F(forms.Form):widgets=forms.MultipleChoiceField(choices=choices,widget=forms.CheckboxSelectMultiple,required=False,label=_("Dashboard-Elemente"))
    form=F(request.POST if request.method=="POST" else None,initial={"widgets":instance.widgets})
    if form.is_valid():
        instance.widgets=form.cleaned_data["widgets"] + [key for key in instance.widgets if key not in visible];instance.save();return redirect("dashboard")
    return render(request,"ledger/form.html",{"title":_("Dashboard anpassen"),"form":form,"back":"dashboard"})
