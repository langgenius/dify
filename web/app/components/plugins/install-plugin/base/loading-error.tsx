'use client'
import type { FC } from 'react'
import { CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/plugins/card/base/placeholder'

const LoadingError: FC = () => {
  const { t } = useTranslation(['plugin'])
  return (
    <div className="flex items-center space-x-2">
      <CheckboxSkeleton className="shrink-0" />
      <div className="relative grow rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-4 pb-3 shadow-xs">
        <div className="flex">
          <div className="relative flex h-10 w-10 items-center justify-center gap-2 rounded-[10px] border-[0.5px] border-state-destructive-border bg-state-destructive-hover p-1 backdrop-blur-xs">
            <div className="flex size-5 items-center justify-center">
              <span
                aria-hidden
                className="i-custom-vender-other-group h-4 w-3.5 text-text-quaternary"
              />
            </div>
            <div className="absolute -inset-e-1 -bottom-1 rounded-full border-2 border-components-panel-bg bg-state-destructive-solid">
              <span
                aria-hidden="true"
                className="i-ri-close-line size-3 text-text-primary-on-surface"
              />
            </div>
          </div>
          <div className="ms-3 grow">
            <div className="flex h-5 items-center system-md-semibold text-text-destructive">
              {t(($) => $['installModal.pluginLoadError'], { ns: 'plugin' })}
            </div>
            <div className="mt-0.5 system-xs-regular text-text-tertiary">
              {t(($) => $['installModal.pluginLoadErrorDesc'], { ns: 'plugin' })}
            </div>
          </div>
        </div>
        <LoadingPlaceholder className="mt-3 w-105" />
      </div>
    </div>
  )
}
export default React.memo(LoadingError)
