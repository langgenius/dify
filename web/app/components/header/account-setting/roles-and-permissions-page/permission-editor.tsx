import type {
  PermissionCatalogGroup,
  PermissionCatalogItem,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { AccessLevelDefinition } from './access-levels'
import type { PermissionSection, PermissionSelection } from './permission-checklist'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { SearchInput } from '@/app/components/base/search-input'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { isWorkspacePermissionVisible } from '../workspace-permission-visibility'
import {
  getAccessLevelNameKey,
  getAccessLevels,
  getDefaultSetPermissions,
  RESOURCE_TYPES,
} from './access-levels'
import { MissingRequirement, PermissionChecklist } from './permission-checklist'
import {
  getPermissionDescription,
  getPermissionGroupName,
  getPermissionName,
} from './permission-text'
import { permissionSetListOptions } from './queries'

/** The icons these areas have in the main navigation and in settings. */
const GROUP_ICONS: Readonly<Record<string, string>> = {
  agent: 'i-custom-vender-main-nav-agent',
  app: 'i-custom-vender-main-nav-studio-v2',
  billing: 'i-ri-money-dollar-circle-line',
  credential: 'i-ri-key-2-line',
  dataset: 'i-custom-vender-main-nav-knowledge-v2',
  integration: 'i-custom-vender-main-nav-integrations-v2',
  skill: 'i-custom-vender-main-nav-skill',
  workspace: 'i-ri-building-line',
}

const NO_LEVELS: AccessLevelDefinition[] = []

const isResourceType = (key: string): key is RbacResourceType =>
  RESOURCE_TYPES.some((resourceType) => resourceType === key)

/** Edits or shows every permission of a role, one area of the product at a time. */
export function PermissionEditor({
  roleId,
  keys,
  onKeysChange,
}: Omit<PermissionSelection, 'defaultSetPermissions' | 'grantableKeys'> & { roleId?: string }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: catalog } = useSuspenseQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {} }),
  )
  const [search, setSearch] = useState('')
  const query = search.trim().toLocaleLowerCase()
  const areas = catalog.groups ?? []
  const grantableKeys = new Set(
    areas.flatMap((group) => group.permissions?.map(({ key }) => key) ?? []),
  )
  const groups = [
    ...areas.filter(({ group_key }) => isResourceType(group_key)),
    ...areas.filter(({ group_key }) => !isResourceType(group_key)),
  ].flatMap((group) => {
    const permissions = (group.permissions ?? []).filter(({ key }) =>
      isWorkspacePermissionVisible(key, deploymentEdition),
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
              grantableKeys,
              onKeysChange,
            }
            return isResourceType(key) ? (
              <ResourcePermissionArea key={key} resourceType={key} roleId={roleId} {...areaProps} />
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
  ...props
}: Omit<PermissionAreaProps, 'defaultSetPermissions'> & {
  resourceType: RbacResourceType
  roleId?: string
}) {
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data } = useSuspenseQuery(permissionSetListOptions(resourceType, language))
  const matrix = data.items ?? []

  return (
    <PermissionArea
      resourceType={resourceType}
      levels={getAccessLevels(resourceType, matrix)}
      defaultSetPermissions={roleId ? getDefaultSetPermissions(roleId, matrix) : undefined}
      {...props}
    />
  )
}

function PermissionArea({
  group,
  matches,
  resourceType,
  levels = NO_LEVELS,
  ...selection
}: PermissionAreaProps & {
  resourceType?: RbacResourceType
  levels?: AccessLevelDefinition[]
}) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const locale = useLocale()
  const [isExpanded, setIsExpanded] = useState(false)
  const { keys, grantableKeys, onKeysChange, defaultSetPermissions } = selection
  const held = group.permissions.filter(
    ({ key }) => keys.has(key) || defaultSetPermissions?.has(key),
  )
  const levelIndex = (key: string) => levels.findIndex((level) => level.keys.has(key))
  // The summary is cut to two lines, so what gives the most control comes first.
  const summary = new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(
    [...held]
      .sort((a, b) => levelIndex(b.key) - levelIndex(a.key))
      .map(({ key, name }) => getPermissionName(t, key, name)),
  )
  const previewKey = resourceType && `${resourceType}.acl.preview`
  const isPreviewMissing =
    previewKey &&
    grantableKeys.has(previewKey) &&
    held.some(({ key }) => levelIndex(key) >= 0) &&
    !held.some(({ key }) => key === previewKey)

  return (
    <Collapsible open={isExpanded || matches !== undefined} onOpenChange={setIsExpanded}>
      <CollapsibleTrigger
        disabled={matches !== undefined}
        className="group/area flex min-h-0 w-full min-w-0 items-center justify-start gap-3 rounded-none px-4 py-3 text-start -outline-offset-2 hover:not-data-disabled:bg-state-base-hover-subtle"
      >
        <span
          aria-hidden
          className={cn(
            'size-4 shrink-0 self-start text-text-tertiary',
            GROUP_ICONS[group.group_key] ?? 'i-ri-shield-user-line',
          )}
        />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="system-sm-semibold text-text-primary">
            {getPermissionGroupName(t, group.group_key, group.group_name)}
          </span>
          <span className="line-clamp-2 system-xs-regular text-text-tertiary">
            {summary || t(($) => $['level.none'])}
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
        <div className="flex flex-col gap-3 border-t border-divider-subtle bg-background-section px-2 py-3 sm:ps-9">
          {isPreviewMissing && onKeysChange && (
            <MissingRequirement
              name={getPermissionName(t, previewKey)}
              onGrant={() => onKeysChange(new Set([...keys, previewKey]))}
              className="px-2"
            />
          )}
          <PermissionSections
            permissions={matches ?? group.permissions}
            isFiltered={matches !== undefined}
            resourceType={resourceType}
            levels={levels}
            {...selection}
          />
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

/** Groups the permissions of an area by the access level that first includes them. */
export function PermissionSections({
  permissions,
  resourceType,
  levels,
  isFiltered = false,
  className,
  ...selection
}: PermissionSelection & {
  permissions: PermissionCatalogItem[]
  resourceType?: RbacResourceType
  levels: AccessLevelDefinition[]
  isFiltered?: boolean
  className?: string
}) {
  const { t } = useTranslation(['permission'])
  const levelOf = (key: string) => levels.find((definition) => definition.keys.has(key))?.level
  const sections: PermissionSection[] = resourceType
    ? [
        {
          id: 'workspace',
          title: t(($) => $['checklist.workspaceScope']),
          permissions: permissions.filter(({ key }) => !levelOf(key)),
        },
        ...levels.map(({ level }) => ({
          id: level,
          title:
            level === 'full'
              ? t(($) => $['checklist.manage'])
              : t(($) => $[getAccessLevelNameKey(resourceType, level)]),
          permissions: permissions.filter(({ key }) => levelOf(key) === level),
        })),
      ]
    : [{ id: 'all', permissions }]

  return (
    <PermissionChecklist
      sections={sections}
      canToggleSections={!isFiltered}
      className={className}
      {...selection}
    />
  )
}
