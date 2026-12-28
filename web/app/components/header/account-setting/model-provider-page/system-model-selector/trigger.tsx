import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useQueries } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { preloadSystemModelDialog, systemModelDialog } from './handle'
import { systemModelTypes } from './types'

export function SystemModelTrigger() {
  const { t } = useTranslation(['modelProvider'])
  const noneConfigured = useQueries({
    queries: systemModelTypes.map((modelType) =>
      consoleQuery.workspaces.current.defaultModel.get.queryOptions({
        input: { query: { model_type: modelType } },
      }),
    ),
    combine: (results) => results.every(({ data }) => data !== undefined && !data.data),
  })
  const warning = t(($) => $['modelProvider.noneConfigured'], { ns: 'modelProvider' })

  return (
    <div
      className={
        noneConfigured
          ? 'relative inline-flex shrink-0 items-center gap-2 overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur py-1 ps-2.5 pe-1 shadow-xs backdrop-blur-[5px]'
          : 'contents'
      }
    >
      {noneConfigured && (
        <>
          <div className="pointer-events-none absolute -inset-px bg-[linear-gradient(119deg,rgba(247,144,9,0.25)_0%,rgba(255,255,255,0)_100%)] opacity-40" />
          <div className="relative flex shrink-0 items-center gap-1">
            <span
              aria-hidden
              className="i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary"
            />
            <span
              className="shrink-0 system-sm-medium whitespace-nowrap text-text-primary"
              title={warning}
            >
              {warning}
            </span>
          </div>
        </>
      )}
      <div className={noneConfigured ? 'relative shrink-0' : 'contents'}>
        <DialogTrigger
          handle={systemModelDialog}
          render={<Button variant={noneConfigured ? 'primary' : 'secondary'} size="sm" />}
          className={cn(
            'relative',
            noneConfigured ? 'h-6 px-1.5 text-xs font-medium' : 'h-8 px-3 system-sm-medium',
          )}
          onPointerEnter={preloadSystemModelDialog}
          onFocus={preloadSystemModelDialog}
        >
          <span aria-hidden className="i-ri-brain-2-line size-3.5" />
          {t(($) => $['modelProvider.systemModelSettings'], { ns: 'modelProvider' })}
        </DialogTrigger>
      </div>
    </div>
  )
}
