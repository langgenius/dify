import type { PermissionCatalogItem } from '@dify/contracts/api/console/workspaces/types.gen'
import type { SelectorKey, TFunction } from 'i18next'

type PermissionTextT = TFunction<['permission', 'permissionDescriptions', 'permissionKeys']>

// Permission keys come from the catalog API, so these are reviewed open-key boundaries. The
// catalog's own text is not localized and only stands in for keys without a translation.

export const getPermissionGroupName = (t: PermissionTextT, key: string, fallback: string) =>
  t(`group.${key}` as SelectorKey, { ns: 'permission', defaultValue: fallback })

export const getPermissionName = (t: PermissionTextT, key: string, fallback = key) =>
  t(key as SelectorKey, { ns: 'permissionKeys', defaultValue: fallback })

export const getPermissionDescription = (
  t: PermissionTextT,
  { key, description }: PermissionCatalogItem,
) => t(key as SelectorKey, { ns: 'permissionDescriptions', defaultValue: description ?? '' })
