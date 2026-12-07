from django.urls import path

from operations.module_ui import home_view, resource_urls

from .forms import CompanyForm
from .models import Company
from .services import save_company

app_name = "organization"

urlpatterns = [
    path("", home_view("Organisation", [
        ("Company profile", "organization:companies_list", "organization.view_company"),
    ], lambda request: [("Companies", Company.all_objects.filter(is_deleted=False).count())]), name="home"),
]

# Include inactive companies so a deactivated profile can still be reviewed and reactivated.
urlpatterns += resource_urls(
    model=Company, slug="companies", form_class=CompanyForm, save=save_company,
    columns=["Company", "TIN", "Registration", "Email", "Phone", "Active"],
    fields=["name", "tin", "registration_number", "email", "phone", "is_active"],
    search_fields=["name", "tin", "registration_number", "email"],
    queryset=lambda: Company.all_objects.filter(is_deleted=False).order_by("name"),
)
