"""Bridge admitted trial references to the existing ORM generation runtime.

AppGenerateService and its generators still own their internal database and
provider operations. Keep that compatibility here until their migration.
"""

import logging
from collections.abc import Mapping
from typing import override

from core.app.entities.app_invoke_entities import InvokeFrom
from repositories.trial_app_repository import TrialAppRepository
from services.app_generate_service import AppGenerateService
from services.trial_app_access_service import TrialAppRef
from services.trial_app_generation_service import GenerationResponse, GenerationStream, TrialAppGenerationRuntime

logger = logging.getLogger(__name__)


class AppGenerateServiceRuntime(TrialAppGenerationRuntime):
    def __init__(
        self,
        *,
        trials: TrialAppRepository,
        app_generation: AppGenerateService,
    ) -> None:
        self._trials = trials
        self._app_generation = app_generation

    @override
    def generate(
        self, *, app: TrialAppRef, account_id: str, args: Mapping[str, object], streaming: bool
    ) -> GenerationResponse:
        stream: GenerationStream | None = None
        try:
            with self._trials.generation_context(app, account_id) as (app_model, account, session):
                response: GenerationResponse = self._app_generation.generate(
                    app_model=app_model,
                    user=account,
                    args=args,
                    invoke_from=InvokeFrom.EXPLORE,
                    record_run_start=False,
                    session=session,
                    streaming=streaming,
                )
                if not isinstance(response, Mapping):
                    stream = response
                return response
        except BaseException:
            # A failed commit or session close leaves ownership with this adapter.
            if stream is not None:
                try:
                    stream.close()
                except BaseException:
                    logger.warning("Failed to close an undelivered trial generation stream")
            raise
