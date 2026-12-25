from django.urls import path
from . import views as v
urlpatterns=[
 path("finanzen/",v.home,name="redux_finance"),
 path("finanzen/beitraege/",v.contributions,name="redux_dues"),
 path("finanzen/beitraege/erzeugen/",v.generate_view,name="redux_generate"),
 path("finanzen/beitraege/<uuid:pk>/erinnern/",v.reminder,name="redux_reminder"),
 path("finanzen/buchen/",v.booking,name="redux_book"),
 path("finanzen/<uuid:pk>/storno/",v.reverse_view,name="redux_reverse"),
 path("finanzen/jahr/<int:year>/abschluss/",v.close_year,name="redux_close"),
 path("finanzen/bericht/<str:format>/",v.report,name="redux_report"),
 path("finanzen/jahr/<int:year>/bericht/",v.archive_report,name="redux_archive_report"),
 path("finanzen/wiederkehrend/<uuid:pk>/buchen/",v.recurring,name="redux_recurring"),
 path("finanzen/auslage/<uuid:pk>/",v.reimburse,name="redux_reimburse"),
 path("verwaltung/<str:key>/",v.resource,name="redux_resource"),
 path("verwaltung/<str:key>/<uuid:pk>/",v.resource,name="redux_resource_edit"),
 path("dokumente/",v.documents,name="redux_documents"),
 path("dokumente/<uuid:pk>/datei/",v.download,name="redux_download"),
 path("termine/kalender.ics",v.calendar_export,name="redux_calendar"),
 path("dashboard/anpassen/",v.preferences,name="redux_preferences"),
]
from . import integration as i
urlpatterns += [
 path("api/v1/<str:resource>/",i.api,name="redux_api"),
 path("integrationen/",i.tokens,name="redux_integrations"),
 path("integrationen/token/<uuid:pk>/widerrufen/",i.revoke,name="redux_revoke_token"),
 path("integrationen/vorschlaege/<uuid:pk>/",i.confirm,name="redux_confirm"),
 path("dokumente/<uuid:pk>/paperless/",i.paperless,name="redux_paperless"),
]
