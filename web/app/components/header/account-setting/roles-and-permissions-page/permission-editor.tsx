import type {
  PermissionCatalogGroup,
  PermissionCatalogItem,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { WorkspacePermissionVisibility } from '../workspace-permission-visibility'
import type { ResourceLevels } from './access-levels'
import type { PermissionSelection } from './permission-checklist'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { SearchInput } from '@/app/components/base/search-input'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import {
  isWorkspacePermissionVisible,
  useWorkspacePermissionVisibility,
} from '../workspace-permission-visibility'
import { AccessLevelLabel } from './access-level-label'
import {
  getAccessLevels,
  getDefaultSetPermissions,
  getResourceAccess,
  RESOURCE_TYPES,
} from './access-levels'
import { GroupIcon } from './group-icon'
import { PermissionChecklist } from './permission-checklist'
import {
  getPermissionDescription,
  getPermissionGroupName,
  getPermissionName,
} from './permission-text'
import { permissionSetListOptions, roleCatalogOptions } from './queries'

const isResourceType = (key: string): key is RbacResourceType =>
  RESOURCE_TYPES.some((resourceType) => resourceType === key)

/** Edits or shows every permission of a role, one area of the product at a time. */
export function PermissionEditor({
  roleId,
  keys,
  onKeysChange,
}: Omit<PermissionSelection, 'defaultSetPermissions'> & { roleId?: string }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const visibility = useWorkspacePermissionVisibility()
  const { data: catalog } = useSuspenseQuery(roleCatalogOptions())
  const [search, setSearch] = useState('')
  const query = search.trim().toLocaleLowerCase()
  const areas = catalog.groups ?? []
  const groups = [
    ...areas.filter(({ group_key }) => isResourceType(group_key)),
    ...areas.filter(({ group_key }) => !isResourceType(group_key)),
  ].flatMap((group) => {
    const permissions = (group.permissions ?? []).filter(({ key }) =>
      isWorkspacePermissionVisible(key, visibility),
    )
    const matches = permissions.filter((permission) =>
      `${getPermissionName(t, permission.key, permission.name)} ${getPermissionDescription(t, permission)}`
        .toLocaleLowerCase()
        .includes(query),
    )
    return matches.length > 0 ? [{ ...group, permissions, matches }] : []
  })

  return (
    <div className="flex flex-col gap-3">
      <SearchInput
        value={search}
        onValueChange={setSearch}
        onKeyDown={(event) => {
          // Enter would submit the form that the editor is part of.
          if (event.key === 'Enter') event.preventDefault()
        }}
        aria-label={t(($) => $['permissionList.search'])}
        placeholder={t(($) => $['permissionList.search'])}
      />
      {groups.length === 0 ? (
        <p className="py-10 text-center system-sm-regular text-text-tertiary">
          {t(($) => $['permissionList.noPermissionsFound'])}
        </p>
      ) : (
        <div className="divide-y divide-divider-subtle overflow-hidden rounded-xl border border-divider-regular">
          {groups.map(({ matches, ...group }) => {
            const { group_key: key } = group
            const areaProps = {
              group,
              matches: query ? matches : undefined,
              keys,
              onKeysChange,
            }
            return isResourceType(key) ? (
              <ResourcePermissionArea
                key={key}
                resourceType={key}
                roleId={roleId}
                visibility={visibility}
                {...areaProps}
              />
            ) : (
              <PermissionArea key={key} {...areaProps} />
            )
          })}
        </div>
      )}
    </div>
  )
}

type PermissionAreaProps = PermissionSelection & {
  group: PermissionCatalogGroup & { permissions: PermissionCatalogItem[] }
  /** The permissions a search found. The area stays open while there are any. */
  matches?: PermissionCatalogItem[]
}

/** An area whose permissions add up to access levels, on top of the role's default sets. */
function ResourcePermissionArea({
  resourceType,
  roleId,
  visibility,
  ...props
}: Omit<PermissionAreaProps, 'defaultSetPermissions'> & {
  resourceType: RbacResourceType
  roleId?: string
  visibility: WorkspacePermissionVisibility
}) {
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data } = useSuspenseQuery(permissionSetListOptions(resourceType, language))
  const matrix = data.items ?? []

  return (
    <PermissionArea
      resource={{
        type: resourceType,
        levels: getAccessLevels(resourceType, matrix, (key) =>
          isWorkspacePermissionVisible(key, visibility),
        ),
      }}
      defaultSetPermissions={roleId ? getDefaultSetPermissions(roleId, matrix) : undefined}
      {...props}
    />
  )
}

function PermissionArea({
  group,
  matches,
  resource,
  ...selection
}: PermissionAreaProps & {
  resource?: ResourceLevels
}) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const locale = useLocale()
  const [isExpanded, setIsExpanded] = useState(false)
  const { keys, defaultSetPermissions } = selection
  const held = group.permissions.filter(
    ({ key }) => keys.has(key) || defaultSetPermissions?.has(key),
  )
  const levelIndex = (key: string) =>
    resource?.levels.findIndex((level) => level.keys.has(key)) ?? -1
  // The summary is cut to two lines, so what gives the most control comes first.
  const summary = new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(
    [...held]
      .sort((a, b) => levelIndex(b.key) - levelIndex(a.key))
      .map(({ key, name }) => getPermissionName(t, key, name)),
  )

  return (
    <Collapsible open={isExpanded || matches !== undefined} onOpenChange={setIsExpanded}>
      <CollapsibleTrigger
        disabled={matches !== undefined}
        className="group/area flex min-h-0 w-full min-w-0 items-start justify-start gap-3 rounded-none px-4 py-3 text-start -outline-offset-2 hover:not-data-disabled:bg-state-base-hover-subtle"
      >
        <GroupIcon groupKey={group.group_key} />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate system-sm-semibold text-text-primary">
              {getPermissionGroupName(t, group.group_key, group.group_name)}
            </span>
            {resource && held.length > 0 && (
              <AccessLevelLabel
                access={getResourceAccess(
                  resource.levels,
                  group.permissions.map(({ key }) => key),
                  new Set([...keys, ...(defaultSetPermissions?.keys() ?? [])]),
                )}
                resourceType={resource.type}
                className="shrink-0 system-xs-regular text-text-secondary"
              />
            )}
          </span>
          {/* The open list shows the same permissions. */}
          <span className="grid grid-rows-[1fr] transition-[grid-template-rows,opacity,visibility] duration-150 ease-out group-data-panel-open/area:invisible group-data-panel-open/area:grid-rows-[0fr] group-data-panel-open/area:opacity-0 motion-reduce:transition-none">
            <span className="overflow-hidden">
              <span className="mt-0.5 line-clamp-2 system-xs-regular text-text-tertiary">
                {summary || t(($) => $['level.none'])}
              </span>
            </span>
          </span>
        </span>
        <span className="flex w-14 shrink-0 items-center justify-end gap-1 system-xs-regular text-text-tertiary tabular-nums">
          {held.length}/{group.permissions.length}
          <span
            aria-hidden
            className={cn(
              'i-ri-arrow-down-s-line size-4 transition-transform group-data-panel-open/area:rotate-180 motion-reduce:transition-none',
              matches && 'invisible',
            )}
          />
        </span>
      </CollapsibleTrigger>
      <CollapsiblePanel hiddenUntilFound>
        <PermissionChecklist
          permissions={matches ?? group.permissions}
          isFiltered={matches !== undefined}
          resource={resource}
          className="border-t border-divider-subtle bg-background-section px-2 py-3 sm:ps-9"
          {...selection}
        />
      </CollapsiblePanel>
    </Collapsible>
  )
}
