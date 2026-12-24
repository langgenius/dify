import type {
  PermissionCatalogItem,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { KeyboardEvent } from 'react'
import type { AccessLevelDefinition } from './access-levels'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { cn } from '@langgenius/dify-ui/cn'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessLevelNameKey } from './access-levels'
import { PERMISSION_REQUIREMENTS } from './permission-requirements'
import { getPermissionDescription, getPermissionName } from './permission-text'

export type PermissionSelection = {
  keys: ReadonlySet<string>
  /** Permissions the owner of the selection can hold. A permission set holds no workspace ones. */
  grantableKeys: ReadonlySet<string>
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
  requiredKey,
  className,
  ...selection
}: PermissionSelection & {
  permissions: PermissionCatalogItem[]
  resourceType?: RbacResourceType
  levels?: AccessLevelDefinition[]
  /** Whether a search left out some permissions. A group cannot be toggled as a whole then. */
  isFiltered?: boolean
  /** A permission that the selection as a whole needs. */
  requiredKey?: string
  className?: string
}) {
  const { t } = useTranslation(['permission'])
  const containerRef = useRef<HTMLDivElement>(null)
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
    <div ref={containerRef} tabIndex={-1} className={cn('outline-hidden', className)}>
      <div className="flex flex-col gap-4">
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
      {selection.onKeysChange && (
        <MissingRequirements
          permissions={permissions}
          requiredKey={requiredKey}
          {...selection}
          onKeysChange={(keys) => {
            selection.onKeysChange?.(keys)
            // The button that was used goes away with the requirement.
            containerRef.current?.focus({ preventScroll: true })
          }}
        />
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
      {title && (
        <div className="mb-0.5 flex items-center gap-2 px-2 py-1">
          {canToggle && (
            <Checkbox
              parent
              id={`${id}-parent`}
              disabled={permissions.every(({ key }) => defaultSetPermissions.has(key))}
              onKeyDown={preventEnterSubmit}
            />
          )}
          <label
            id={`${id}-title`}
            htmlFor={canToggle ? `${id}-parent` : undefined}
            className="system-sm-semibold text-text-secondary"
          >
            {title}
          </label>
        </div>
      )}
      <PermissionItems
        permissions={permissions}
        isNested={title !== undefined && canToggle}
        {...selection}
      />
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
          'col-start-2 system-sm-medium text-text-secondary after:absolute after:inset-0',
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
      <p id={`${id}-description`} className="col-start-2 system-xs-regular text-text-tertiary">
        {defaultSetName === undefined
          ? description
          : t(($) => $['checklist.fromSet'], { name: defaultSetName })}
      </p>
    </li>
  )
}

/**
 * Names what the selection still needs to be of full use. It follows the list, so that a click does
 * not move the checkboxes under the pointer.
 */
function MissingRequirements({
  permissions,
  requiredKey,
  keys,
  grantableKeys,
  onKeysChange,
  defaultSetPermissions = NO_DEFAULT_PERMISSIONS,
}: PermissionSelection & { permissions: PermissionCatalogItem[]; requiredKey?: string }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const locale = useLocale()
  const isHeld = (key: string) => keys.has(key) || defaultSetPermissions.has(key)
  const isMissing = (key: string) => grantableKeys.has(key) && !isHeld(key)
  const dependents = new Map<string, string[]>()
  if (requiredKey && isMissing(requiredKey)) dependents.set(requiredKey, [])
  for (const { key, name } of permissions) {
    const required = PERMISSION_REQUIREMENTS[key]
    if (!required || !isHeld(key) || !isMissing(required)) continue
    dependents.set(required, [...(dependents.get(required) ?? []), getPermissionName(t, key, name)])
  }

  return (
    // Always in the page, so that the first requirement is announced too.
    <div role="status">
      {dependents.size > 0 && (
        <ul className="mt-4 px-2 system-xs-regular text-text-warning">
          {[...dependents].map(([required, names]) => (
            <li key={required}>
              {names.length > 0 && (
                <>
                  <span className="system-xs-medium">
                    {new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(
                      names,
                    )}
                  </span>
                  {' · '}
                </>
              )}
              {t(($) => $['checklist.requires'], { permission: getPermissionName(t, required) })}{' '}
              {/* Managing roles is control over every permission, so it is only granted by choosing it. */}
              {required !== 'workspace.role.manage' && (
                <button
                  type="button"
                  className="rounded-sm system-xs-medium text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  onClick={() => onKeysChange?.(new Set([...keys, required]))}
                >
                  {t(($) => $['checklist.grantRequired'])}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
