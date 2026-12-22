"""Imports every module's ORM models so `Base.metadata` knows every table.

Add one import line per module that defines models.
"""

from app.access import models as access_models
from app.access.models import Base
from app.agreements import models as agreements_models
from app.applications import models as applications_models
from app.cases import models as cases_models
from app.complaints import models as complaints_models
from app.evidence import models as evidence_models
from app.inspections import models as inspections_models
from app.issues import models as issues_models
from app.listings import models as listings_models
from app.marketplace import models as marketplace_models
from app.messages import models as messages_models
from app.move_out import models as move_out_models
from app.notifications import models as notifications_models
from app.properties import models as properties_models
from app.rent import models as rent_models
from app.tenancies import models as tenancies_models
from app.viewings import models as viewings_models

__all__ = [
    "Base",
    "access_models",
    "agreements_models",
    "applications_models",
    "cases_models",
    "complaints_models",
    "evidence_models",
    "inspections_models",
    "issues_models",
    "listings_models",
    "marketplace_models",
    "messages_models",
    "move_out_models",
    "notifications_models",
    "properties_models",
    "rent_models",
    "tenancies_models",
    "viewings_models",
]
