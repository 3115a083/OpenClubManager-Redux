"""Optional, narrowly scoped integrations. External writers submit proposals only."""
import hashlib
import hmac
import json
import secrets
import uuid
from datetime import timedelta
from urllib.request import Request, build_opener, HTTPRedirectHandler
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST
from django.contrib import messages
from django.utils.translation import gettext as _
from club.models import Access
from club.permissions import FINANCE
from club.views import club_required
from .forms import BookingForm, TokenForm
from .models import Account, Demand, Token, Proposal, Entry
from .services import book, lock, log, summary, outstanding, document_path
from .views import document_access, allowed, READ_FIN

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def outbound(url, data, headers, timeout=10):
    with build_opener(NoRedirect()).open(Request(url,data=data,headers=headers,method="POST"),timeout=timeout) as response:
        return response.read(65536)

def active_token(token):
    if token.revoked or token.expires <= timezone.now() or not token.user.is_active:
        return None
    return Access.objects.filter(club=token.club,user=token.user,role__in=READ_FIN).first()

def bearer(request):
    if not settings.REDUX_API_ENABLED:raise Http404
    value=request.headers.get("Authorization","")
    if not value.startswith("Bearer ") or len(value)>150:return None,None
    token=Token.objects.select_related("club","user").filter(digest=hashlib.sha256(value[7:].encode()).hexdigest()).first()
    return (token,active_token(token)) if token else (None,None)

def failure(message, code):
    return JsonResponse({"error":message},status=code)

def serialize_proposal(p):
    return {"id":str(p.pk),"status":p.status,"confirmation_path":"/integrationen/vorschlaege/"+str(p.pk)+"/","expires":p.expires.isoformat()}

@csrf_exempt
@require_http_methods(["GET","POST"])
def api(request, resource):
    token,access=bearer(request)
    if not access:return failure("invalid_token",401)
    club=token.club
    if request.method=="GET":
        if resource=="accounts":
            return JsonResponse({"accounts":[{"id":a.pk,"name":a.name} for a in Account.objects.filter(club=club,active=True)[:500]]})
        if resource=="summary":
            try:s=summary(club,int(request.GET.get("year",timezone.localdate().year)))
            except (ValueError,ValidationError):return failure("invalid_year",400)
            return JsonResponse({k:s[k] for k in ("income","expense","balance","open","accounts","categories","projects")})
        if resource=="dues":
            # External clients get opaque identifiers, not personal contact data.
            return JsonResponse({"dues":[{"id":d.pk,"period":d.period,"due":d.due,"amount":d.amount,"open":outstanding(d)} for d in Demand.objects.filter(club=club).prefetch_related("allocations__entry")[:500]]})
        return failure("not_found",404)
    if resource!="proposals":return failure("not_found",404)
    if not token.write or access.role not in FINANCE:return failure("forbidden",403)
    if request.content_type!="application/json" or len(request.body)>16384:return failure("invalid_body",400)
    try:
        data=json.loads(request.body)
        if not isinstance(data,dict):raise ValueError()
        if set(data)-set(BookingForm.base_fields):raise ValueError()
        if any(not isinstance(v,str) for k,v in data.items() if k!="demands"):raise ValueError()
        if not isinstance(data.get("demands",[]),list) or len(data.get("demands",[]))>100 or any(not isinstance(v,str) for v in data.get("demands",[])):raise ValueError()
        key=uuid.UUID(data["request_id"])
    except (ValueError,KeyError,TypeError):return failure("invalid_body",400)
    form=BookingForm(data,club=club)
    if not form.is_valid():return JsonResponse({"error":"validation","fields":form.errors.get_json_data()},status=400)
    with transaction.atomic():
        lock(club)
        existing=Proposal.objects.filter(token=token,request_id=key).first()
        if existing:
            if existing.payload!=data:return failure("idempotency_conflict",409)
            return JsonResponse(serialize_proposal(existing))
        if Proposal.objects.filter(token=token,status="pending",expires__gt=timezone.now()).count()>=100:return failure("proposal_limit",429)
        proposal=Proposal.objects.create(club=club,token=token,payload=data,request_id=key,expires=timezone.now()+timedelta(days=1))
        log(club,token.user,"proposal.created",proposal)
    return JsonResponse(serialize_proposal(proposal),status=201)

@club_required
@require_http_methods(["GET","POST"])
def tokens(request):
    if not settings.REDUX_API_ENABLED:raise Http404
    allowed(request,FINANCE|{"auditor"})
    form=TokenForm(request.POST if request.method=="POST" else None)
    value=None
    if form.is_valid():
        if form.cleaned_data["write"] and request.role not in FINANCE:raise Http404
        value=secrets.token_urlsafe(48)
        token=Token.objects.create(club=request.club,user=request.user,label=form.cleaned_data["label"],digest=hashlib.sha256(value.encode()).hexdigest(),write=form.cleaned_data["write"],expires=timezone.now()+timedelta(days=form.cleaned_data["days"]))
        log(request.club,request.user,"token.created",token)
        form=TokenForm()
    return render(request,"ledger/integrations.html",{"title":_("Integrationen"),"form":form,"new_token":value,"tokens":Token.objects.filter(club=request.club,user=request.user),"proposals":Proposal.objects.filter(club=request.club,status="pending")[:100] if request.role in FINANCE else [],"active":"integrations"})

@club_required
@require_POST
def revoke(request,pk):
    if not settings.REDUX_API_ENABLED:raise Http404
    with transaction.atomic():
        lock(request.club);t=get_object_or_404(Token,club=request.club,user=request.user,pk=pk)
        t.revoked=True;t.save(update_fields=["revoked"]);log(request.club,request.user,"token.revoked",t)
    return redirect("redux_integrations")

@club_required
@require_http_methods(["GET","POST"])
def confirm(request,pk):
    if not settings.REDUX_API_ENABLED:raise Http404
    allowed(request,FINANCE)
    p=get_object_or_404(Proposal,club=request.club,pk=pk)
    form=BookingForm(p.payload,club=request.club)
    form.is_valid()
    if request.method=="POST":
        try:
            with transaction.atomic():
                lock(request.club);p=Proposal.objects.select_related("token","token__user").get(pk=p.pk,club=request.club)
                if p.status!="pending":raise ValidationError(_("Vorschlag bereits bearbeitet."))
                if request.POST.get("action")=="reject":p.status="rejected"
                elif request.POST.get("action")=="approve":
                    a=active_token(p.token)
                    if not a or a.role not in FINANCE or not p.token.write or p.expires<=timezone.now():raise ValidationError(_("Vorschlag abgelaufen oder Zugang entzogen."))
                    form=BookingForm(p.payload,club=request.club)
                    if not form.is_valid():raise ValidationError(_("Ungültiger Vorschlag."))
                    data=form.payload();data["request_id"]=uuid.uuid5(p.token_id,str(p.request_id))
                    p.entry=book(request.club,request.user,**data);p.status="approved"
                else:raise ValidationError(_("Ungültige Aktion."))
                p.save();log(request.club,request.user,"proposal."+p.status,p)
            return redirect("redux_integrations")
        except (ValidationError,IntegrityError) as exc:form.add_error(None,exc if isinstance(exc,ValidationError) else _("Buchung fehlgeschlagen."))
    display=[(f.label,form.cleaned_data.get(f.name,f.value())) for f in form.visible_fields()]
    return render(request,"ledger/proposal.html",{"title":_("Buchungsvorschlag bestätigen"),"proposal":p,"form":form,"display":display})

@club_required
@require_POST
def paperless(request,pk):
    doc=document_access(request,pk)
    allowed(request,FINANCE if doc.financial else {"admin","board","secretary"})
    if not settings.REDUX_PAPERLESS_URL or not settings.REDUX_PAPERLESS_TOKEN:raise Http404
    try:
        with transaction.atomic():
            lock(request.club);doc.refresh_from_db()
            if doc.paperless_ref:return redirect("redux_documents")
            data=document_path(doc).read_bytes()
            if hashlib.sha256(data).hexdigest()!=doc.sha256:raise ValidationError(_("Datei wurde verändert."))
            boundary=uuid.uuid4().hex
            body=(f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n'.encode()+doc.title.encode()+f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="document.{"pdf" if doc.mime=="application/pdf" else "png" if doc.mime=="image/png" else "jpg"}"\r\nContent-Type: {doc.mime}\r\n\r\n'.encode()+data+f'\r\n--{boundary}--\r\n'.encode())
            result=json.loads(outbound(settings.REDUX_PAPERLESS_URL.rstrip("/")+"/api/documents/post_document/",body,{"Authorization":"Token "+settings.REDUX_PAPERLESS_TOKEN,"Content-Type":"multipart/form-data; boundary="+boundary}))
            doc.paperless_ref=str(uuid.UUID(str(result)));doc.save(update_fields=["paperless_ref"]);log(request.club,request.user,"document.paperless_queued",doc)
        messages.success(request,_("An Paperless übergeben. Importstatus dort prüfen."))
    except (ValueError,OSError,ValidationError):messages.error(request,_("Paperless-Übergabe fehlgeschlagen. Importstatus vor erneutem Versuch prüfen."))
    return redirect("redux_documents")
