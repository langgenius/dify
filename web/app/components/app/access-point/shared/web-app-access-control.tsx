'use client'

import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'

type WebAppAccessControlEntryProps = {
  accessConfigured: boolean
  accessIcon: string
  accessLabel: string
  disabled: boolean
  onClick: () => void
}

export function WebAppAccessControlEntrySkeleton({ loading }: { loading: boolean }) {
  const { t } = useTranslation(['common'])

  return (
    <div className="-mt-1 px-4 pb-3">
      <div
        role={loading ? 'status' : undefined}
        aria-label={loading ? t(($) => $.loading, { ns: 'common' }) : undefined}
        aria-hidden={loading ? undefined : true}
        className="flex h-9 w-full items-center gap-1.5 rounded-lg border-[0.5px] border-divider-subtle bg-background-section ps-2.5 pe-2"
      >
        <span aria-hidden className="i-ri-global-line size-4 shrink-0 text-text-disabled" />
        {loading && <SkeletonText className="w-[42%] system-sm-regular" />}
        <span
          aria-hidden
          className="ms-auto i-ri-arrow-right-s-line size-4 shrink-0 text-text-disabled"
        />
      </div>
    </div>
  )
}

export function WebAppAccessControlEntry({
  accessConfigured,
  accessIcon,
  accessLabel,
  disabled,
  onClick,
}: WebAppAccessControlEntryProps) {
  const { t } = useTranslation(['app'])

  return (
    <div className="-mt-1 px-4 pb-3">
      <button
        type="button"
        className="flex min-h-9 w-full items-center gap-x-0.5 rounded-lg border-[0.5px] border-divider-subtle bg-background-section py-1 ps-2.5 pe-2 text-start outline-hidden hover:bg-state-base-hover-alt focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:hover:bg-background-section"
        disabled={disabled}
        onClick={onClick}
      >
        <div className="flex grow items-center gap-x-1.5 overflow-hidden pe-1">
          <span aria-hidden className={`${accessIcon} size-4 shrink-0 text-text-secondary`} />
          <div className="min-w-0 grow">
            <span className="system-sm-regular wrap-break-word text-text-secondary">
              {accessLabel}
            </span>
          </div>
        </div>
        {!accessConfigured && (
          <span className="shrink-0 system-xs-regular text-text-tertiary">
            {t(($) => $['publishApp.notSet'], { ns: 'app' })}
          </span>
        )}
        <div className="flex size-4 shrink-0 items-center justify-center">
          <span aria-hidden className="i-ri-arrow-right-s-line size-4 text-text-quaternary" />
        </div>
      </button>
    </div>
  )
}
