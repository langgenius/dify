import type {
  PermissionCatalogItem,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { KeyboardEvent } from 'react'
import type { AccessLevelDefinition } from './access-levels'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { cn } from '@langgenius/dify-ui/cn'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { getAccessLevelNameKey } from './access-levels'
import { getPermissionDescription, getPermissionName } from './permission-text'

export type PermissionSelection = {
  keys: ReadonlySet<string>
  /** Omitted when the permissions can only be read. */
  onKeysChange?: (keys: ReadonlySet<string>) => void
  /** Permissions held through an assigned permission set, by its name. They cannot be cleared here. */
  defaultSetPermissions?: ReadonlyMap<string, string>
}

type PermissionSection = {
  id: string
  title?: string
  permissions: PermissionCatalogItem[]
}

const NO_LEVELS: AccessLevelDefinition[] = []
const NO_DEFAULT_PERMISSIONS: ReadonlyMap<string, string> = new Map()

/** Enter on a checkbox submits the form around it, which would save a half-finished selection. */
const preventEnterSubmit = (event: KeyboardEvent) => {
  if (event.key === 'Enter') event.preventDefault()
}

/** Lists the permissions of an area, by the access level that first includes them. */
export function PermissionChecklist({
  permissions,
  resourceType,
  levels = NO_LEVELS,
  isFiltered = false,
  className,
  ...selection
}: PermissionSelection & {
  permissions: PermissionCatalogItem[]
  resourceType?: RbacResourceType
  levels?: AccessLevelDefinition[]
  /** Whether a search left out some permissions. A group cannot be toggled as a whole then. */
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
    <div className={cn('flex flex-col gap-4', className)}>
      {sections.map(
        (section) =>
          section.permissions.length > 0 && (
            <PermissionGroup
              key={section.id}
              section={section}
              canToggle={!isFiltered && section.permissions.length > 1}
              {...selection}
            />
          ),
      )}
    </div>
  )
}

function PermissionGroup({
  section: { title, permissions },
  canToggle,
  ...selection
}: PermissionSelection & { section: PermissionSection; canToggle: boolean }) {
  const id = useId()
  const { keys, onKeysChange, defaultSetPermissions = NO_DEFAULT_PERMISSIONS } = selection
  if (!onKeysChange)
    return (
      <section>
        {title && <h4 className="mb-1 px-2 system-xs-semibold text-text-tertiary">{title}</h4>}
        <PermissionItems permissions={permissions} isNested={false} {...selection} />
      </section>
    )

  const canToggleAny = canToggle && permissions.some(({ key }) => !defaultSetPermissions.has(key))

  return (
    <CheckboxGroup
      aria-labelledby={title && `${id}-title`}
      value={permissions.flatMap(({ key }) =>
        keys.has(key) || defaultSetPermissions.has(key) ? [key] : [],
      )}
      allValues={permissions.map(({ key }) => key)}
      onValueChange={(checkedKeys) => {
        const nextKeys = new Set(keys)
        for (const { key } of permissions) {
          if (defaultSetPermissions.has(key)) continue
          if (checkedKeys.includes(key)) nextKeys.add(key)
          else nextKeys.delete(key)
        }
        onKeysChange(nextKeys)
      }}
    >
      {title &&
        (canToggle ? (
          <label
            className={cn(
              'mb-0.5 flex w-fit items-center gap-2 rounded-lg px-2 py-1 system-sm-semibold text-text-secondary',
              canToggleAny && 'cursor-pointer hover:bg-state-base-hover',
            )}
          >
            <Checkbox
              parent
              aria-labelledby={`${id}-title`}
              disabled={!canToggleAny}
              onKeyDown={preventEnterSubmit}
            />
            <span id={`${id}-title`}>{title}</span>
          </label>
        ) : (
          // In line with the titles of the groups that have a checkbox.
          <p
            id={`${id}-title`}
            className="mb-0.5 py-1 ps-8 pe-2 system-sm-semibold text-text-secondary"
          >
            {title}
          </p>
        ))}
      <PermissionItems permissions={permissions} isNested={title !== undefined} {...selection} />
    </CheckboxGroup>
  )
}

function PermissionItems({
  permissions,
  isNested,
  ...selection
}: PermissionSelection & { permissions: PermissionCatalogItem[]; isNested: boolean }) {
  return (
    <ul className={cn('grid gap-x-4 sm:grid-cols-2', isNested && 'ps-6')}>
      {permissions.map((permission) => (
        <PermissionItem key={permission.key} permission={permission} {...selection} />
      ))}
    </ul>
  )
}

function PermissionItem({
  permission,
  keys,
  onKeysChange,
  defaultSetPermissions = NO_DEFAULT_PERMISSIONS,
}: PermissionSelection & { permission: PermissionCatalogItem }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const id = useId()
  const defaultSetName = defaultSetPermissions.get(permission.key)
  const granted = keys.has(permission.key) || defaultSetName !== undefined
  const name = getPermissionName(t, permission.key, permission.name)
  const description = getPermissionDescription(t, permission)

  if (!onKeysChange)
    return (
      <li className="flex gap-2 px-2 py-1.5">
        <span
          role="img"
          aria-label={granted ? t(($) => $['checklist.granted']) : t(($) => $['checklist.denied'])}
          className={cn(
            'size-4 shrink-0',
            granted
              ? 'i-ri-check-line text-text-accent'
              : 'i-ri-subtract-line text-text-quaternary',
          )}
        />
        <span className="flex min-w-0 flex-col gap-0.5">
          <span
            className={cn(
              'system-sm-medium',
              granted ? 'text-text-secondary' : 'text-text-tertiary',
            )}
          >
            {name}
          </span>
          <span className="system-xs-regular text-text-tertiary">{description}</span>
        </span>
      </li>
    )

  return (
    <li
      className={cn(
        'relative grid grid-cols-[auto_minmax(0,1fr)] content-start gap-x-2 gap-y-0.5 rounded-lg px-2 py-1.5',
        !defaultSetName && 'hover:bg-state-base-hover',
      )}
    >
      <label
        htmlFor={id}
        className={cn(
          'col-start-2 system-sm-regular text-text-secondary after:absolute after:inset-0',
          !defaultSetName && 'cursor-pointer',
        )}
      >
        {name}
      </label>
      <Checkbox
        id={id}
        value={permission.key}
        disabled={defaultSetName !== undefined}
        aria-describedby={`${id}-description`}
        className="relative col-start-1 row-start-1"
        onKeyDown={preventEnterSubmit}
      />
      <div id={`${id}-description`} className="col-start-2 system-xs-regular text-text-tertiary">
        <p>{description}</p>
        {defaultSetName !== undefined && (
          <p>{t(($) => $['checklist.fromSet'], { name: defaultSetName })}</p>
        )}
      </div>
    </li>
  )
}
