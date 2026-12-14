"""Image capabilities shared by External Agent assets, references and monitoring."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .contracts import ExternalAssetStore, ExternalIconURLs


@dataclass(frozen=True, slots=True)
class ExternalIconResolver:
    store: ExternalAssetStore
    signer: ExternalIconURLs

    def image_urls(self, tenant_id: str, icons: Iterable[tuple[str | None, str | None]]) -> Mapping[str, str]:
        """For visible (type, value) pairs, sign only ordinary workspace images in one batch.

        Unavailable and temporary uploads have no URL. The ownership read finishes
        before signing, and neither step changes the stored icon.
        """
        image_ids = tuple(icon for kind, icon in icons if kind == "image" and icon is not None)
        if not image_ids:
            return {}
        owned = self.store.owned_icon_file_ids(tenant_id=tenant_id, file_ids=image_ids)
        return self.signer.image_urls(tuple(owned))
