import type { MissingRequirement } from './permission-requirements'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { getPermissionName } from './permission-text'

/** Names a permission that the selection still needs, next to the action that saves it. */
export function RequirementHint({
  requirement,
  onGrant,
}: {
  requirement?: MissingRequirement
  onGrant: (key: string) => void
}) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const containerRef = useRef<HTMLDivElement>(null)

  return (
    // Always in the page, so that the first requirement is announced too.
    <div ref={containerRef} role="status" tabIndex={-1} className="outline-hidden">
      {requirement && (
        <p className="system-xs-regular text-text-warning">
          <span className="system-xs-medium">{getPermissionName(t, requirement.key)}</span>
          {' · '}
          {t(($) => $['checklist.requires'], {
            permission: getPermissionName(t, requirement.requiredKey),
          })}
          {/* Managing roles is control over every permission, so it is only granted by choosing it. */}
          {requirement.requiredKey !== 'workspace.role.manage' && (
            <>
              {' '}
              <button
                type="button"
                className="rounded-sm system-xs-medium text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={() => {
                  onGrant(requirement.requiredKey)
                  // The button goes away with the requirement.
                  containerRef.current?.focus()
                }}
              >
                {t(($) => $['checklist.grantRequired'])}
              </button>
            </>
          )}
        </p>
      )}
    </div>
  )
}
