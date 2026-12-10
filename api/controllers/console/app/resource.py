"""Translate workspace resource lookup failures at the Console HTTP boundary."""

from typing import override

from flask_restx import Resource

from controllers.console.app.error import AppNotFoundError, AppQuotaDisabledError
from services.agent.errors import AgentQuotaDisabledError
from services.app.console_service import ConsoleAppNotFoundError, ConsoleResourceQuotaDisabledError


class ConsoleAppResource(Resource):
    @override
    def dispatch_request(self, *args, **kwargs):
        try:
            return super().dispatch_request(*args, **kwargs)
        except ConsoleResourceQuotaDisabledError as error:
            if error.resource_type == "agent":
                raise AgentQuotaDisabledError() from error
            raise AppQuotaDisabledError() from error
        except ConsoleAppNotFoundError as error:
            raise AppNotFoundError(str(error) or None) from error
