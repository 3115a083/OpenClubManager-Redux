from datetime import date
from decimal import Decimal
import uuid
from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from club.forms import ScopedForm
from .models import *
class ReduxModelForm(ScopedForm):
    def clean(self):
        data=super().clean()
        if self._meta.model==Assignment:
            if data.get("reduction",0)>0 and data.get("tariff") and data["reduction"]>data["tariff"].amount:
                self.add_error("reduction",_("Ermäßigung übersteigt den Beitrag."))
            if (data.get("exempt") or data.get("reduction",0)>0) and not data.get("reason"):
                self.add_error("reason",_("Bitte einen Grund angeben."))
        return data

class BookingForm(forms.Form):
    kind=forms.ChoiceField(label=_("Art"),choices=Entry.KINDS)
    account=forms.ModelChoiceField(label=_("Konto / Kasse"),queryset=Account.objects.none())
    target=forms.ModelChoiceField(label=_("Zielkonto"),queryset=Account.objects.none(),required=False)
    amount=forms.DecimalField(label=_("Betrag"),min_value=Decimal(".01"),max_digits=14,decimal_places=2)
    date=forms.DateField(label=_("Buchungsdatum"),widget=forms.DateInput(attrs={"type":"date"}),initial=timezone.localdate)
    text=forms.CharField(label=_("Beschreibung"),max_length=240)
    method=forms.ChoiceField(label=_("Zahlungsart"),choices=Entry.METHODS)
    category=forms.ModelChoiceField(label=_("Kategorie"),queryset=Category.objects.none(),required=False)
    project=forms.ModelChoiceField(label=_("Projekt"),queryset=Project.objects.none(),required=False)
    document=forms.ModelChoiceField(label=_("Beleg"),queryset=Document.objects.none(),required=False)
    demands=forms.ModelMultipleChoiceField(label=_("Forderungen (optional, in Auswahlreihenfolge zuordnen)"),queryset=Demand.objects.none(),required=False)
    request_id=forms.UUIDField(widget=forms.HiddenInput,initial=uuid.uuid4)
    def __init__(self,*args,club,**kwargs):
        super().__init__(*args,**kwargs)
        for key in ["account","target","category","project"]:
            f=self.fields[key];f.queryset=f.queryset.model.objects.filter(club=club,active=True)
        self.fields["document"].queryset=Document.objects.filter(club=club,financial=True)
        self.fields["demands"].queryset=Demand.objects.filter(club=club).select_related("member","tariff").order_by("due","pk")
    def payload(self):
        from .services import outstanding,paid,ZERO
        data=self.cleaned_data.copy()
        remaining=data["amount"];alloc=[]
        for d in data.pop("demands"):
            n=min(remaining,paid(d) if data["kind"]=="refund" else outstanding(d))
            if n>ZERO:alloc.append((d,n));remaining-=n
        data["allocations"]=alloc
        return data

class GenerateForm(forms.Form):
    tariff=forms.ModelChoiceField(queryset=Tariff.objects.none(),label=_("Beitragsart"))
    year=forms.IntegerField(min_value=1900,max_value=2200,initial=lambda:timezone.localdate().year,label=_("Jahr"))
    def __init__(self,*args,club,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["tariff"].queryset=Tariff.objects.filter(club=club,active=True)

class DocumentForm(forms.Form):
    title=forms.CharField(label=_("Titel"),max_length=160)
    category=forms.CharField(label=_("Kategorie"),max_length=80,required=False)
    financial=forms.BooleanField(label=_("Finanzbeleg"),required=False,initial=True)
    file=forms.FileField(label=_("Datei"),widget=forms.FileInput(attrs={"accept":".pdf,.png,.jpg,.jpeg"}))

class TokenForm(forms.Form):
    label=forms.CharField(label=_("Bezeichnung"),max_length=80)
    write=forms.BooleanField(label=_("Schreibvorschläge erlauben"),required=False)
    days=forms.IntegerField(label=_("Gültigkeit (Tage)"),initial=30,min_value=1,max_value=365)
