import type { RbacResourceType } from '@dify/contracts/api/console/workspaces/types.gen'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { getAccessLevels } from './access-levels'
import { FillPermissionsMenu } from './fill-permissions-menu'
import { PermissionSections } from './permission-editor'
import { permissionSetListOptions } from './queries'

/** Edits or shows the permissions of a permission set. */
export function SetPermissions({
  resourceType,
  isNew = false,
  keys,
  onKeysChange,
}: {
  resourceType: RbacResourceType
  isNew?: boolean
  keys: ReadonlySet<string>
  onKeysChange?: (keys: ReadonlySet<string>) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data } = useSuspenseQuery(permissionSetListOptions(resourceType, language))
  const { data: catalog } = useSuspenseQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog[resourceType].get.queryOptions({
      input: {},
    }),
  )
  const permissions = catalog.groups?.flatMap((group) => group.permissions ?? []) ?? []
  const matrix = data.items ?? []

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h3 className="system-md-semibold text-text-primary">
          {t(($) => $['permissionSet.permissions'])}
        </h3>
        {isNew && onKeysChange && (
          <FillPermissionsMenu
            sources={matrix.flatMap(({ policy }) => (policy ? [policy] : []))}
            hasSelection={keys.size > 0}
            onFill={(policy) => onKeysChange(new Set(policy.permission_keys))}
          />
        )}
      </div>
      <PermissionSections
        permissions={permissions}
        grantableKeys={new Set(permissions.map(({ key }) => key))}
        resourceType={resourceType}
        levels={getAccessLevels(resourceType, matrix)}
        keys={keys}
        onKeysChange={onKeysChange}
        className="rounded-xl border border-divider-regular px-2 py-3"
      />
    </>
  )
}
