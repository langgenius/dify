"""Why a member or channel change was refused."""


class SpaceMembersError(Exception):
    """Base of the member and channel refusals."""


class SpaceMembersRequestInvalidError(SpaceMembersError):
    """The change breaks a rule of Dify's records, such as a member outside the workspace."""
