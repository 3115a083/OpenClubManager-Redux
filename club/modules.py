"""Presentation preferences; module visibility does not change authorizations."""
from django.utils.translation import gettext_lazy as _
from django.conf import settings

MODULES = (
    ('groups', _('Gruppen')), ('family', _('Familien')),
    ('events', _('Termine')), ('news', _('Vereinsnews')),
    ('tasks', _('Aufgaben')), ('shifts', _('Dienstpläne')),
    ('minutes', _('Protokolle')), ('birthdays', _('Geburtstage')),
    ('inventory', _('Inventar')), ('loans', _('Leihgaben')),
    ('resolutions', _('Beschlüsse')), ('projects', _('Projekte und Veranstaltungen')),
    ('budgets', _('Budgets')), ('recurrences', _('Wiederkehrende Ausgaben')),
    ('reimbursements', _('Auslagenerstattung')),
)

def default_hidden_modules():
    return ['family']

def hidden_modules(club):
    return set(club.hidden_modules) if club and not settings.REDUX_LEGACY_FINANCE else set()
