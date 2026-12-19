from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, Table, insert
from sqlalchemy.orm import Session

from folio.agent_runtime.contracts import ActorIdentity
from folio.context_domain import ContextConfig, ContextCreate
from folio.context_models import ContextCurrentSnapshotRow, ContextSnapshotRow
from folio.context_service import ContextApplicationService
from folio.knowledge import build_engine
from folio.session_service import SessionApplicationService, SessionContextSnapshotIncomplete
from folio.workspaces import WorkspaceService
from tests.db import migrate
