from django.urls import path
from django.views.generic import RedirectView

from . import accounting_views, business_views, campaign_views, global_views, multiple_views, review_views
from .database_export import database_export
from . import incomplete_views
from . import salary_views
from . import financial_views
from . import export_views
from . import export_async_views
from .history_views import event_detail
from .validation_migration_views import archived_validation

app_name = "reconciliation"
urlpatterns = [
    path("historiques/reprise/<int:pk>/", archived_validation, name="migration-history"),
    path("exports/", export_views.exports, name="exports"),
    path("exports/async/preview/", export_async_views.preview, name="export-preview"),
    path("exports/async/requests/", export_async_views.create, name="export-create"),
    path("exports/async/current/", export_async_views.current, name="export-current"),
    path("exports/async/<uuid:pk>/", export_async_views.status, name="export-status"),
    path("exports/async/<uuid:pk>/cancel/", export_async_views.cancel, name="export-cancel"),
    path("exports/async/<uuid:pk>/download/", export_async_views.download, name="export-download"),
    path('historiques/<str:kind>/<int:pk>/', event_detail, name='history-event'),
    path('validation/reaffectations/apercu/<uuid:pk>/', salary_views.preview_detail, name='salary-preview'),
    path('validation/reaffectations/generees/', salary_views.generated_list, name='salary-generated'),
    path('validation/reaffectations/generees/<int:pk>/', salary_views.generated_detail, name='salary-detail'),
    path("validation/comptabilises-incomplets/projet/<str:project_code>/", incomplete_views.project_detail, name="incomplete-project"),
    path("cadrage/", accounting_views.accounting_list, name="accounting-list"),
    path("cadrage/projet/<int:pk>/", accounting_views.accounting_detail, name="accounting-detail"),
    path("validation/controles/<int:pk>/", global_views.global_control_detail, name="global-control-detail"),
    path("validation/controles/<int:pk>/actions/", financial_views.control_actions, name="financial-actions"),
    path("campagnes/inventaire/<int:pk>/", business_views.inventory_detail, name="inventory-detail"),
    path("administration/export-json/", database_export, name="database-export"),
    path("campagnes/<int:pk>/multiples/", multiple_views.control_list, name="multiples"),
    path("multiples/<int:pk>/", multiple_views.control_detail, name="multiple-detail"),
    path("campagnes/<int:pk>/audit/", multiple_views.audit_export, name="campaign-audit"),
    path("campagnes/", campaign_views.campaign_list, name="campaigns"),
    path("campagnes/<int:pk>/", campaign_views.campaign_detail, name="campaign"),
    path("campagnes/<int:pk>/export/", campaign_views.campaign_export, name="campaign-export"),
    path("campagnes/lignes/<int:pk>/", campaign_views.campaign_review, name="campaign-review"),
    path("validation/", review_views.review_list, name="reviews"),
    path("validation/export/", review_views.conservation_export, name="conservation-export"),
    path("validation/<int:pk>/", review_views.review_detail, name="review-detail"),
    path("", RedirectView.as_view(pattern_name="reconciliation:reviews", query_string=True)),
]
