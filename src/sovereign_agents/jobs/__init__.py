"""The jobs, by name. Each reads, stages and never applies on its own."""

from __future__ import annotations

from .customer_messages import SPEC as CUSTOMER_MESSAGES
from .spec import JobSpec
from .supplier_reorders import SPEC as SUPPLIER_REORDERS

JOBS: dict[str, JobSpec] = {spec.name: spec for spec in (SUPPLIER_REORDERS, CUSTOMER_MESSAGES)}
