"""Redux's club-scoped business data. Posted journal entries are append-only."""
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.conf import settings
from club.models import Scoped, Member, Event, Minutes

def money(**kwargs):
    return models.DecimalField(max_digits=14, decimal_places=2, **kwargs)

class Named(Scoped):
    name = models.CharField(_("Name"), max_length=160)
    active = models.BooleanField(_("Aktiv"), default=True)
    class Meta:
        abstract = True
        ordering = ["name"]
    def __str__(self):
        return self.name

class Account(Named):
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["club","name"],name="redux_account_name")]

class Category(Named):
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["club","name"],name="redux_category_name")]

class Project(Named):
    event = models.ForeignKey(Event, on_delete=models.PROTECT, blank=True, null=True, verbose_name=_("Veranstaltung"))
    description = models.TextField(_("Beschreibung"), blank=True, max_length=4000)
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["club","name"],name="redux_project_name")]

class Tariff(Named):
    amount = money(verbose_name=_("Betrag"))
    months = models.PositiveSmallIntegerField(_("Intervall (Monate)"), choices=[(1,_("Monatlich")),(3,_("Quartalsweise")),(6,_("Halbjährlich")),(12,_("Jährlich"))],default=12)
    applies_to_all = models.BooleanField(_("Standardbeitrag"),default=True)
    due_day = models.PositiveSmallIntegerField(_("Fälligkeitstag"), default=1)
    class Meta(Named.Meta):
        constraints = [
            models.UniqueConstraint(fields=["club","name"],name="redux_tariff_name"),
            models.UniqueConstraint(fields=["club"],condition=Q(active=True,applies_to_all=True),name="redux_one_default_tariff"),
            models.CheckConstraint(condition=Q(amount__gt=0,months__in=[1,3,6,12],due_day__gte=1,due_day__lte=28),name="redux_valid_tariff")]

class Assignment(Scoped):
    member = models.ForeignKey(Member,on_delete=models.PROTECT,verbose_name=_("Mitglied"))
    tariff = models.ForeignKey(Tariff,on_delete=models.PROTECT,verbose_name=_("Beitragsart"))
    starts = models.DateField(_("Gültig ab"))
    ends = models.DateField(_("Gültig bis"), null=True,blank=True)
    reduction = money(verbose_name=_("Ermäßigung"),default=0)
    exempt = models.BooleanField(_("Befreit"),default=False)
    reason = models.CharField(_("Grund"),max_length=240,blank=True)
    class Meta:
        ordering = ["-starts"]
        constraints = [models.UniqueConstraint(fields=["member","tariff","starts"],name="redux_assignment_unique"),
            models.CheckConstraint(condition=Q(reduction__gte=0)&(Q(ends__isnull=True)|Q(ends__gte=models.F("starts"))),name="redux_assignment_valid")]
    def __str__(self):
        return f"{self.member} · {self.tariff}"

class Demand(Scoped):
    member = models.ForeignKey(Member,on_delete=models.PROTECT,verbose_name=_("Mitglied"))
    tariff = models.ForeignKey(Tariff,on_delete=models.PROTECT,verbose_name=_("Beitragsart"))
    period = models.DateField(_("Beitragszeitraum"))
    due = models.DateField(_("Fällig am"))
    amount = money(verbose_name=_("Betrag"))
    class Meta:
        ordering = ["due","member_id"]
        constraints = [models.UniqueConstraint(fields=["member","tariff","period"],name="redux_demand_unique"),models.CheckConstraint(condition=Q(amount__gte=0),name="redux_demand_nonnegative")]
    def __str__(self):
        return f"{self.member} · {self.period:%Y-%m} · {self.amount} EUR"

class Document(Scoped):
    title = models.CharField(_("Titel"),max_length=160)
    filename = models.CharField(max_length=255)
    storage_key = models.CharField(max_length=100,unique=True)
    size = models.PositiveBigIntegerField()
    mime = models.CharField(max_length=60)
    sha256 = models.CharField(max_length=64)
    category = models.CharField(_("Kategorie"),max_length=80,blank=True)
    financial = models.BooleanField(_("Finanzbeleg"),default=True)
    paperless_ref = models.CharField(max_length=160,blank=True)
    class Meta:
        ordering = ["-created_at"]
    def __str__(self):
        return self.title

class Year(Scoped):
    year = models.PositiveSmallIntegerField(_("Jahr"))
    closed_at = models.DateTimeField(null=True,blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["club","year"],name="redux_year_unique")]
        ordering = ["-year"]

class Entry(Scoped):
    KINDS = [("income",_("Einnahme")),("expense",_("Ausgabe")),("payment",_("Beitragszahlung")),("refund",_("Rückerstattung")),("transfer",_("Umbuchung")),("opening",_("Anfangsbestand"))]
    METHODS = [("cash",_("Bar")),("transfer",_("Überweisung")),("other",_("Sonstiges"))]
    kind = models.CharField(_("Art"),max_length=10,choices=KINDS)
    account = models.ForeignKey(Account,on_delete=models.PROTECT,related_name="entries",verbose_name=_("Konto / Kasse"))
    target = models.ForeignKey(Account,on_delete=models.PROTECT,related_name="incoming_transfers",blank=True,null=True,verbose_name=_("Zielkonto"))
    amount = money(verbose_name=_("Betrag"))
    date = models.DateField(_("Buchungsdatum"),default=timezone.localdate)
    text = models.CharField(_("Beschreibung"),max_length=240)
    method = models.CharField(_("Zahlungsart"),choices=METHODS,max_length=10,default="transfer")
    category = models.ForeignKey(Category,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Kategorie"))
    project = models.ForeignKey(Project,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Projekt"))
    document = models.ForeignKey(Document,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Beleg"))
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True)
    reversal_of = models.OneToOneField("self",on_delete=models.PROTECT,null=True,blank=True,related_name="reversal")
    request_id = models.UUIDField()
    class Meta:
        ordering = ["-date","-created_at"]
        constraints = [models.UniqueConstraint(fields=["club","request_id"],name="redux_entry_request"),models.CheckConstraint(condition=Q(amount__gt=0),name="redux_entry_positive"),models.CheckConstraint(condition=(Q(kind="transfer",target__isnull=False)&~Q(account=models.F("target")))|(~Q(kind="transfer")&Q(target__isnull=True)),name="redux_entry_transfer")]
    def __str__(self):
        return f"{self.date} · {self.text} · {self.amount} EUR"

class Allocation(Scoped):
    entry = models.ForeignKey(Entry,on_delete=models.PROTECT,related_name="allocations")
    demand = models.ForeignKey(Demand,on_delete=models.PROTECT,related_name="allocations")
    amount = money()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry","demand"],name="redux_allocation_unique"),models.CheckConstraint(condition=Q(amount__gt=0),name="redux_allocation_positive")]

class Budget(Scoped):
    year = models.PositiveSmallIntegerField(_("Jahr"))
    name = models.CharField(_("Name"),max_length=160)
    amount = money(verbose_name=_("Budget"))
    category = models.ForeignKey(Category,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Kategorie"))
    project = models.ForeignKey(Project,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Projekt"))
    class Meta:
        ordering = ["-year","name"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0),name="redux_budget_positive"),models.UniqueConstraint(fields=["club","year","name"],name="redux_budget_name")]

class Recurrence(Named):
    account = models.ForeignKey(Account,on_delete=models.PROTECT,verbose_name=_("Konto"))
    category = models.ForeignKey(Category,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Kategorie"))
    project = models.ForeignKey(Project,on_delete=models.PROTECT,null=True,blank=True,verbose_name=_("Projekt"))
    amount = money(verbose_name=_("Betrag"))
    next_date = models.DateField(_("Nächste Fälligkeit"))
    months = models.PositiveSmallIntegerField(_("Intervall (Monate)"),choices=Tariff._meta.get_field("months").choices,default=1)
    class Meta(Named.Meta):
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0,months__in=[1,3,6,12]),name="redux_recurrence_valid")]

class Reimbursement(Scoped):
    member = models.ForeignKey(Member,on_delete=models.PROTECT,verbose_name=_("Mitglied"))
    description = models.CharField(_("Beschreibung"),max_length=240)
    amount = money(verbose_name=_("Betrag"))
    document = models.ForeignKey(Document,on_delete=models.PROTECT,verbose_name=_("Beleg"))
    approved_at = models.DateTimeField(null=True,blank=True)
    paid_entry = models.OneToOneField(Entry,on_delete=models.PROTECT,null=True,blank=True)
    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0),name="redux_reimbursement_positive")]

class Inventory(Named):
    number = models.CharField(_("Inventarnummer"),max_length=60)
    condition = models.CharField(_("Zustand"),max_length=160,blank=True)
    acquired = models.DateField(_("Anschaffung am"),blank=True,null=True)
    cost = money(verbose_name=_("Anschaffungskosten"),default=0)
    location = models.CharField(_("Standort"),max_length=160,blank=True)
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["club","number"],name="redux_inventory_number"),models.CheckConstraint(condition=Q(cost__gte=0),name="redux_inventory_cost")]

class Loan(Scoped):
    item = models.ForeignKey(Inventory,on_delete=models.PROTECT,verbose_name=_("Gegenstand"))
    member = models.ForeignKey(Member,on_delete=models.PROTECT,verbose_name=_("Mitglied"))
    starts = models.DateField(_("Ausgeliehen am"),default=timezone.localdate)
    due = models.DateField(_("Rückgabe fällig"),null=True,blank=True)
    returned = models.DateField(_("Zurückgegeben am"),null=True,blank=True)
    class Meta:
        ordering = ["-starts"]
        constraints = [models.UniqueConstraint(fields=["item"],condition=Q(returned__isnull=True),name="redux_one_active_loan"),models.CheckConstraint(condition=(Q(due__isnull=True)|Q(due__gte=models.F("starts")))&(Q(returned__isnull=True)|Q(returned__gte=models.F("starts"))),name="redux_loan_dates")]

class Resolution(Scoped):
    minutes = models.ForeignKey(Minutes,on_delete=models.PROTECT,verbose_name=_("Protokoll"))
    title = models.CharField(_("Beschluss"),max_length=160)
    text = models.TextField(_("Text"),max_length=6000)
    status = models.CharField(_("Status"),choices=[("proposed",_("Entwurf")),("approved",_("Beschlossen")),("rejected",_("Abgelehnt"))],default="proposed",max_length=12)
    class Meta:
        ordering = ["-created_at"]

class CustomField(Named):
    class Meta(Named.Meta):
        constraints = [models.UniqueConstraint(fields=["club","name"],name="redux_field_name")]

class CustomValue(Scoped):
    field = models.ForeignKey(CustomField,on_delete=models.PROTECT,verbose_name=_("Feld"))
    member = models.ForeignKey(Member,on_delete=models.PROTECT,verbose_name=_("Mitglied"))
    value = models.CharField(_("Wert"),max_length=500,blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["field","member"],name="redux_field_value")]

class Preferences(Scoped):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    widgets = models.JSONField(default=list)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["club","user"],name="redux_preferences_unique")]

class Report(Scoped):
    year = models.PositiveSmallIntegerField()
    document = models.ForeignKey(Document,on_delete=models.PROTECT)
    generated_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-generated_at"]

class Token(Scoped):
    label = models.CharField(_("Bezeichnung"),max_length=80)
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    digest = models.CharField(max_length=64,unique=True)
    write = models.BooleanField(_("Schreibvorschläge erlauben"),default=False)
    expires = models.DateTimeField()
    revoked = models.BooleanField(default=False)

class Proposal(Scoped):
    token = models.ForeignKey(Token,on_delete=models.PROTECT)
    payload = models.JSONField()
    request_id = models.UUIDField()
    expires = models.DateTimeField()
    status = models.CharField(max_length=12,default="pending",choices=[("pending",_("Offen")),("approved",_("Bestätigt")),("rejected",_("Abgelehnt"))])
    entry = models.ForeignKey(Entry,on_delete=models.PROTECT,null=True,blank=True)
    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["token","request_id"],name="redux_proposal_unique")]

class Outbox(Scoped):
    topic = models.CharField(max_length=80)
    object_id = models.UUIDField()
    sent_at = models.DateTimeField(null=True,blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    class Meta:
        ordering = ["created_at"]
