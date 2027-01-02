"""Composition of Trial App use cases."""

from dataclasses import dataclass

from adapters.trial.generation import AppGenerateServiceRuntime
from repositories.trial_app_repository import TrialAppRepository
from services.app_generate_service import AppGenerateService
from services.trial_app_access_service import TrialAppAccessService
from services.trial_app_generation_service import TrialAppGenerationService
from services.trial_app_usage import TrialAppUsage


@dataclass(frozen=True, slots=True)
class TrialAppServices:
    access: TrialAppAccessService
    generation: TrialAppGenerationService
    usage: TrialAppUsage


def build_trial_app_services(
    *,
    trial_apps: TrialAppRepository,
    app_generation: AppGenerateService,
) -> TrialAppServices:
    return TrialAppServices(
        access=TrialAppAccessService(apps=trial_apps),
        generation=TrialAppGenerationService(
            runtime=AppGenerateServiceRuntime(
                trials=trial_apps,
                app_generation=app_generation,
            ),
            usage=trial_apps,
        ),
        usage=trial_apps,
    )
