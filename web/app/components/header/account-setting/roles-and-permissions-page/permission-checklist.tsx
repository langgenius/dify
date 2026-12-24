import type { PermissionCatalogItem } from '@dify/contracts/api/console/workspaces/types.gen'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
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

export type PermissionSection = {
  id: string
  title?: string
  permissions: PermissionCatalogItem[]
}

const NO_DEFAULT_PERMISSIONS: ReadonlyMap<string, string> = new Map()

export function PermissionChecklist({
  sections,
  className,
  ...selection
}: PermissionSelection & { sections: PermissionSection[]; className?: string }) {
  return (
    <div className={cn('flex flex-col gap-4', className)}>
      {sections.map(
        (section) =>
          section.permissions.length > 0 && (
            <section key={section.id}>
              {section.title && (
                <h4 className="mb-1 px-2 system-xs-semibold text-text-tertiary">{section.title}</h4>
              )}
              <ul className="grid gap-x-4 sm:grid-cols-2">
                {section.permissions.map((permission) => (
                  <PermissionItem key={permission.key} permission={permission} {...selection} />
                ))}
              </ul>
            </section>
          ),
      )}
    </div>
  )
}

function PermissionItem({
  permission,
  keys,
  grantableKeys,
  onKeysChange,
  defaultSetPermissions = NO_DEFAULT_PERMISSIONS,
}: PermissionSelection & { permission: PermissionCatalogItem }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const id = useId()
  const defaultSetName = defaultSetPermissions.get(permission.key)
  const granted = keys.has(permission.key) || defaultSetName !== undefined
  const requiredKey = PERMISSION_REQUIREMENTS[permission.key]
  const isRequirementMissing =
    granted &&
    requiredKey &&
    grantableKeys.has(requiredKey) &&
    !keys.has(requiredKey) &&
    !defaultSetPermissions.has(requiredKey)
  const name = getPermissionName(t, permission.key, permission.name)
  const description = getPermissionDescription(t, permission)

  if (!onKeysChange)
    return (
      <li className="flex gap-2 px-2 py-1.5">
        <span
          role="img"
          aria-label={granted ? t(($) => $['checklist.granted']) : t(($) => $['checklist.denied'])}
          className={cn(
            'mt-0.5 size-4 shrink-0',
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
    <li>
      <div
        className={cn(
          'relative grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-0.5 rounded-lg px-2 py-1.5',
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
          checked={granted}
          disabled={defaultSetName !== undefined}
          aria-describedby={`${id}-description`}
          className="relative col-start-1 row-start-1 mt-0.5"
          onCheckedChange={(checked) => {
            const nextKeys = new Set(keys)
            if (checked) nextKeys.add(permission.key)
            else nextKeys.delete(permission.key)
            onKeysChange(nextKeys)
          }}
        />
        <p id={`${id}-description`} className="col-start-2 system-xs-regular text-text-tertiary">
          {defaultSetName === undefined
            ? description
            : t(($) => $['checklist.fromSet'], { name: defaultSetName })}
        </p>
      </div>
      {isRequirementMissing && (
        <p className="ms-8 me-2 mb-1.5 system-xs-regular text-text-warning">
          {t(($) => $['checklist.requires'], { permission: getPermissionName(t, requiredKey) })}{' '}
          <button
            type="button"
            className="rounded-sm system-xs-medium text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => onKeysChange(new Set([...keys, requiredKey]))}
          >
            {t(($) => $['checklist.grantRequired'])}
          </button>
        </p>
      )}
    </li>
  )
}
