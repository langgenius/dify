import type {
  PermissionCatalogGroup,
  PermissionCatalogItem,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { AccessLevel, AccessLevelDefinition, ResourceAccess } from './access-levels'
import type { PermissionSection, PermissionSelection } from './permission-checklist'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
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
import { AccessLevelLabel } from './access-level-label'
import {
  getAccessLevelNameKey,
  getAccessLevels,
  getDefaultSetPermissions,
  getResourceAccess,
  RESOURCE_TYPES,
} from './access-levels'
import { PermissionChecklist } from './permission-checklist'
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
        className="sm:w-70"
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
  const { keys, onKeysChange, defaultSetPermissions } = selection
  const heldKeys = new Set([...keys, ...(defaultSetPermissions?.keys() ?? [])])
  const held = group.permissions.filter(({ key }) => heldKeys.has(key))
  const access = resourceType && getResourceAccess(levels, heldKeys)
  const currentLevel = levels.find(({ level }) => level === access?.level)
  const heldBeyondLevel = new Intl.ListFormat(locale, {
    style: 'short',
    type: 'conjunction',
  }).format(
    held
      .filter(({ key }) => !currentLevel?.keys.has(key))
      .map(({ key, name }) => getPermissionName(t, key, name)),
  )
  const summary = [currentLevel?.description, heldBeyondLevel].filter(Boolean).join(' ')
  const name = getPermissionGroupName(t, group.group_key, group.group_name)

  return (
    <Collapsible open={isExpanded || matches !== undefined} onOpenChange={setIsExpanded}>
      <div className="relative px-4 py-3 has-[>button:hover]:bg-state-base-hover-subtle">
        <CollapsibleTrigger
          disabled={matches !== undefined}
          className="group/area flex min-h-0 w-full min-w-0 items-start justify-start gap-3 rounded-lg text-start after:absolute after:inset-0 hover:bg-transparent sm:items-center"
        >
          <span
            aria-hidden
            className={cn(
              'size-4 shrink-0 self-start text-text-tertiary',
              GROUP_ICONS[group.group_key] ?? 'i-ri-shield-user-line',
            )}
          />
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="system-sm-semibold text-text-primary">{name}</span>
            <span className="line-clamp-2 system-xs-regular text-text-tertiary">
              {summary || t(($) => $['level.none'])}
            </span>
          </span>
          {resourceType && <span aria-hidden className="hidden w-36 shrink-0 sm:block" />}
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
        {resourceType && access && (
          <div className="relative ms-7 mt-2 w-36 sm:absolute sm:inset-e-21 sm:top-1/2 sm:ms-0 sm:mt-0 sm:-translate-y-1/2">
            {onKeysChange ? (
              <AccessLevelSelect
                name={name}
                resourceType={resourceType}
                levels={levels}
                access={access}
                defaultKeys={new Set(defaultSetPermissions?.keys())}
                keys={keys}
                onKeysChange={onKeysChange}
              />
            ) : (
              <AccessLevelLabel
                access={access}
                resourceType={resourceType}
                className="system-sm-medium text-text-secondary"
              />
            )}
          </div>
        )}
      </div>
      <CollapsiblePanel hiddenUntilFound>
        <PermissionSections
          permissions={matches ?? group.permissions}
          resourceType={resourceType}
          levels={levels}
          className="border-t border-divider-subtle bg-background-section px-2 py-3 sm:ps-9"
          {...selection}
        />
      </CollapsiblePanel>
    </Collapsible>
  )
}

/** Lists the permissions of an area in the order its access levels add them. */
export function PermissionSections({
  permissions,
  resourceType,
  levels,
  className,
  ...selection
}: PermissionSelection & {
  permissions: PermissionCatalogItem[]
  resourceType?: RbacResourceType
  levels: AccessLevelDefinition[]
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
          title: t(($) => $[getAccessLevelNameKey(resourceType, level)]),
          permissions: permissions.filter(({ key }) => levelOf(key) === level),
        })),
      ]
    : [{ id: 'all', permissions }]

  return <PermissionChecklist sections={sections} className={className} {...selection} />
}

function AccessLevelSelect({
  name,
  resourceType,
  levels,
  access,
  defaultKeys,
  keys,
  onKeysChange,
}: Required<Pick<PermissionSelection, 'keys' | 'onKeysChange'>> & {
  name: string
  resourceType: RbacResourceType
  levels: AccessLevelDefinition[]
  access: ResourceAccess
  /** Held through the role's default sets, so no choice here can take them away. */
  defaultKeys: ReadonlySet<string>
}) {
  const { t } = useTranslation(['permission'])
  const isCustom = !access.level && access.extraKeys.length > 0

  return (
    <Select<AccessLevel | 'none'>
      value={isCustom ? null : (access.level ?? 'none')}
      onValueChange={(level) => {
        if (!level) return
        const nextKeys = new Set(keys)
        for (const key of levels.at(-1)?.keys ?? []) nextKeys.delete(key)
        for (const key of levels.find((item) => item.level === level)?.keys ?? []) nextKeys.add(key)
        onKeysChange(nextKeys)
      }}
    >
      <SelectTrigger aria-label={t(($) => $['level.selectLabel'], { name })}>
        <SelectValue>
          <AccessLevelLabel access={access} resourceType={resourceType} />
        </SelectValue>
        <SelectIcon />
      </SelectTrigger>
      <SelectContent align="end" className="w-80 max-w-[calc(100vw-2rem)]">
        <SelectItem<'none'>
          value="none"
          disabled={[...defaultKeys].some((key) => levels.at(-1)?.keys.has(key))}
          className="h-auto items-start py-2"
        >
          <SelectItemText>
            <AccessLevelLabel access={{ level: null, extraKeys: [] }} resourceType={resourceType} />
          </SelectItemText>
          <SelectItemIndicator />
        </SelectItem>
        {levels.map(({ level, keys: levelKeys, description }) => (
          <SelectItem<AccessLevel>
            key={level}
            value={level}
            disabled={
              getResourceAccess(levels, new Set([...defaultKeys, ...levelKeys])).level !== level
            }
            className="h-auto items-start py-2"
          >
            <SelectItemText className="flex flex-col gap-0.5 whitespace-normal">
              <AccessLevelLabel access={{ level, extraKeys: [] }} resourceType={resourceType} />
              <span className="ps-5.5 system-xs-regular text-text-tertiary">{description}</span>
            </SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
