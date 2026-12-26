from django.utils.translation import gettext_lazy as _
from .models import Access, ClubLogo
from .permissions import MANAGERS, FINANCE
from .modules import hidden_modules
from django.conf import settings

VERSION = '0.1.2-beta'

def navigation(request):
    context = {'app_version': VERSION}
    if not getattr(request, 'club', None):
        return context
    role = request.role
    hidden = hidden_modules(request.club)
    items = [('dashboard', '/', _('Übersicht'), 'grid', None)]
    if settings.REDUX_LEGACY_FINANCE:
        if role in FINANCE:
            items.append(('finance', '/beitraege/', _('Beiträge & Kasse'), 'wallet', _('Finanzen')))
    else:
        if role in FINANCE | {'auditor'}:
            items.extend([('redux_finance', '/finanzen/', _('Finanzen'), 'wallet', _('Finanzen')), ('redux_dues', '/finanzen/beitraege/', _('Beiträge'), 'wallet', _('Finanzen'))])
        if role in FINANCE | MANAGERS | {'auditor'}:
            items.append(('redux_documents', '/dokumente/', _('Dokumente'), 'file', _('Finanzen')))
    if role != 'auditor':
        if role in MANAGERS:
            items.extend([('members', '/mitglieder/', _('Mitglieder'), 'users', _('Verein')), ('groups', '/gruppen/', _('Gruppen'), 'layers', _('Verein')), ('family', '/familien/', _('Familien'), 'heart', _('Verein')), ('birthdays', '/geburtstage/', _('Geburtstage'), 'gift', _('Verein'))])
        else:
            items.append(('groups', '/gruppen/', _('Gruppen'), 'layers', _('Verein')))
        items.extend([
            ('events', '/termine/', _('Termine'), 'calendar', _('Organisation')),
            ('tasks', '/aufgaben/', _('Aufgaben'), 'check', _('Organisation')),
            ('shifts', '/dienste/', _('Dienstpläne'), 'clock', _('Organisation')),
            ('news', '/news/', _('Vereinsnews'), 'news', _('Organisation')),
            ('minutes', '/protokolle/', _('Protokolle'), 'file', _('Organisation')),
        ])
        if role in MANAGERS and not settings.REDUX_LEGACY_FINANCE:
            items.extend([('resolutions', '/verwaltung/resolutions/', _('Beschlüsse'), 'file', _('Organisation')), ('inventory', '/verwaltung/inventory/', _('Inventar'), 'layers', _('Organisation')), ('loans', '/verwaltung/loans/', _('Leihgaben'), 'layers', _('Organisation'))])
    nav = [dict(key=key, url=url, label=label, icon=icon, section=section) for key,url,label,icon,section in items if key not in hidden]
    context.update(current_club=request.club, has_club_logo=ClubLogo.objects.filter(club=request.club).exists(), role_label=dict(Access.ROLES).get(role), nav=nav, club_accesses=Access.objects.filter(user=request.user).select_related('club'), is_manager=role in MANAGERS, is_finance=role in FINANCE | {'auditor'}, can_book=role in FINANCE, can_upload=role in MANAGERS | FINANCE, hidden_modules=hidden, legacy_finance=settings.REDUX_LEGACY_FINANCE, redux_api_enabled=settings.REDUX_API_ENABLED, is_admin=role=='admin', can_manage_access=role in ('admin','board'))
    return context
