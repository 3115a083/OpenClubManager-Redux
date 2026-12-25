from django.utils.translation import gettext_lazy
from .models import Access, ClubLogo
from .permissions import MANAGERS, FINANCE
from django.conf import settings

def navigation(request):
    if not getattr(request, 'club', None): return {}
    items = [('dashboard', '', gettext_lazy('Übersicht'), 'grid'), ('members', 'mitglieder', gettext_lazy('Mitglieder'), 'users'), ('family', 'familien', gettext_lazy('Familien'), 'heart'), ('groups', 'gruppen', gettext_lazy('Gruppen'), 'layers'), ('events', 'termine', gettext_lazy('Termine'), 'calendar'), ('news', 'news', gettext_lazy('Vereinsnews'), 'news'), ('tasks', 'aufgaben', gettext_lazy('Aufgaben'), 'check'), ('shifts', 'dienste', gettext_lazy('Dienstpläne'), 'clock'), ('minutes', 'protokolle', gettext_lazy('Protokolle'), 'file'), ('finance', 'beitraege', gettext_lazy('Beiträge & Kasse'), 'wallet')]
    nav = [{'key': k, 'url': '/' + path + '/' if path else '/', 'label': label, 'icon': icon} for k, path, label, icon in items if not (path in ('mitglieder', 'familien') and request.role not in MANAGERS) and not (path == 'beitraege' and request.role not in FINANCE)]
    if not settings.REDUX_LEGACY_FINANCE:
        nav = [item for item in nav if item["key"]!="finance"]
        if request.role in FINANCE | {"auditor"}:
            nav += [{"key":"redux_dues","url":"/finanzen/beitraege/","label":gettext_lazy("Beiträge"),"icon":"wallet"},{"key":"redux_finance","url":"/finanzen/","label":gettext_lazy("Finanzen"),"icon":"wallet"}]
        if request.role in FINANCE | MANAGERS | {"auditor"}:
            nav += [{"key":"redux_documents","url":"/dokumente/","label":gettext_lazy("Dokumente"),"icon":"file"}]
        if request.role in MANAGERS:
            nav += [{"key":"inventory","url":"/verwaltung/inventory/","label":gettext_lazy("Inventar"),"icon":"layers"},{"key":"loans","url":"/verwaltung/loans/","label":gettext_lazy("Leihgaben"),"icon":"layers"},{"key":"resolutions","url":"/verwaltung/resolutions/","label":gettext_lazy("Beschlüsse"),"icon":"file"},{"key":"fields","url":"/verwaltung/fields/","label":gettext_lazy("Eigene Mitgliedsfelder"),"icon":"users"},{"key":"values","url":"/verwaltung/values/","label":gettext_lazy("Mitgliedsfeldwerte"),"icon":"users"}]
        if request.role=="auditor":
            nav=[item for item in nav if item["key"] in ("dashboard","redux_dues","redux_finance","redux_documents")]
    if settings.REDUX_API_ENABLED and request.role in FINANCE | {"auditor"}: nav.append({"key":"integrations","url":"/integrationen/","label":gettext_lazy("Integrationen"),"icon":"layers"})
    if request.role in MANAGERS: nav.insert(6, {'key': 'birthdays', 'url': '/geburtstage/', 'label': gettext_lazy('Geburtstage'), 'icon': 'gift'})
    return {'current_club': request.club, 'has_club_logo': ClubLogo.objects.filter(club=request.club).exists(), 'role_label': dict(Access.ROLES).get(request.role), 'nav': nav, 'club_accesses': Access.objects.filter(user=request.user).select_related('club'), 'is_manager': request.role in MANAGERS, 'is_finance': request.role in FINANCE | {'auditor'}, 'legacy_finance':settings.REDUX_LEGACY_FINANCE, 'redux_api_enabled': settings.REDUX_API_ENABLED, 'is_admin': request.role == 'admin', 'can_manage_access': request.role in ('admin', 'board')}
