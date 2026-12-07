'use client'
import type { JSX } from 'react'
import type { InputVar, MoreInfo } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { noop } from 'es-toolkit/function'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ConfigVarModal from '@/app/components/app/configuration/config-var/config-modal'
import Badge from '@/app/components/base/badge'
import InputVarTypeIcon from '../../_base/components/input-var-type-icon'

type Props = {
  className?: string
  readonly: boolean
  payload: InputVar
  onChange?: (item: InputVar, moreInfo?: MoreInfo) => boolean
  onRemove?: () => void
  rightContent?: JSX.Element
  varKeys?: string[]
  showLegacyBadge?: boolean
  canDrag?: boolean
}

const VarItem = ({
  className,
  readonly,
  payload,
  onChange = () => true,
  onRemove = noop,
  rightContent,
  varKeys = [],
  showLegacyBadge = false,
  canDrag,
}: Props) => {
  const { t } = useTranslation(['common', 'workflow'])

  const [isShowEditVarModal, setIsShowEditVarModal] = useState(false)

  const handlePayloadChange = useCallback(
    (payload: InputVar, moreInfo?: MoreInfo) => {
      const isValid = onChange(payload, moreInfo)
      if (!isValid) return
      setIsShowEditVarModal(false)
    },
    [onChange],
  )
  return (
    <div
      className={cn(
        'group/var-item flex h-8 cursor-pointer items-center justify-between rounded-lg border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2.5 shadow-xs hover:shadow-md',
        className,
      )}
    >
      <div className="flex w-0 grow items-center space-x-1">
        <span
          aria-hidden
          className={cn(
            'i-custom-vender-solid-development-variable-02 h-6 w-6',
            cn(
              'size-3.5 text-text-accent',
              canDrag &&
                'group-hover:opacity-0 group-has-[.handle:focus]:opacity-0 group-has-[.handle[aria-pressed=true]]:opacity-0',
            ),
          )}
        />
        <div
          title={payload.variable}
          className="max-w-32.5 shrink-0 truncate text-[13px] font-medium text-text-secondary"
        >
          {payload.variable}
        </div>
        {payload.label && (
          <>
            <div className="shrink-0 text-xs font-medium text-text-quaternary">·</div>
            <div
              title={payload.label as string}
              className="max-w-32.5 truncate text-[13px] font-medium text-text-tertiary"
            >
              {payload.label as string}
            </div>
          </>
        )}
        {showLegacyBadge && (
          <Badge
            text="LEGACY"
            className="shrink-0 border-text-accent-secondary text-text-accent-secondary"
          />
        )}
      </div>
      <div className="ms-2 flex shrink-0 items-center">
        {rightContent || (
          <>
            <div
              className={cn(
                'flex items-center',
                !readonly &&
                  'group-focus-within/var-item:hidden group-hover/var-item:hidden [@media(hover:none)]:hidden',
              )}
            >
              {payload.required && (
                <div className="me-2 text-xs font-normal text-text-tertiary">
                  {t(($) => $['nodes.start.required'], { ns: 'workflow' })}
                </div>
              )}
              <InputVarTypeIcon type={payload.type} className="size-3.5 text-text-tertiary" />
            </div>
            {!readonly && (
              <div className="sr-only flex items-center group-focus-within/var-item:not-sr-only group-hover/var-item:not-sr-only [@media(hover:none)]:not-sr-only">
                <button
                  type="button"
                  aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
                  className="me-1 rounded-md border-none bg-transparent p-1 hover:bg-state-base-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                  onClick={() => setIsShowEditVarModal(true)}
                >
                  <span
                    aria-hidden="true"
                    className="i-custom-vender-solid-general-edit-03 size-4 text-text-tertiary"
                  />
                </button>
                <button
                  type="button"
                  aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
                  className="group rounded-md border-none bg-transparent p-1 hover:bg-state-destructive-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-state-destructive-border focus-visible:outline-solid"
                  onClick={onRemove}
                >
                  <span
                    aria-hidden="true"
                    className="i-ri-delete-bin-line size-4 text-text-tertiary group-hover:text-text-destructive"
                  />
                </button>
              </div>
            )}
          </>
        )}
      </div>
      {isShowEditVarModal && (
        <ConfigVarModal
          isShow
          supportFile
          payload={payload}
          onClose={() => setIsShowEditVarModal(false)}
          onConfirm={handlePayloadChange}
          varKeys={varKeys}
        />
      )}
    </div>
  )
}
export default memo(VarItem)
