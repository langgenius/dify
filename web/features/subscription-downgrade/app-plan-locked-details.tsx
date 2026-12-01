'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { useExportAppDsl } from '@/app/components/app/use-export-app-dsl'
import AppIcon from '@/app/components/base/app-icon'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import Link from '@/next/link'

type AppPlanLockedDetailsProps = Readonly<{
  app: AppDetailWithSite
  canExport: boolean
  canUpgrade: boolean
}>

export function AppPlanLockedDetails({ app, canExport, canUpgrade }: AppPlanLockedDetailsProps) {
  const { t } = useTranslation(['app', 'common'])
  const { exportAppDsl, isExporting } = useExportAppDsl()
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-background-body">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 px-4 md:px-8">
        <div className="flex min-w-0 items-center gap-3">
          <AppIcon size="large" icon={app} />
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className="truncate system-md-semibold text-text-primary" title={app.name}>
              {app.name}
            </p>
            <p className="flex items-center gap-1.5 system-xs-regular text-text-tertiary">
              <span aria-hidden className="i-ri-lock-line size-3 shrink-0" />
              {t(($) => $['studio.planLocked.status'], { ns: 'app' })}
            </p>
          </div>
        </div>
        {canExport && (
          <Button
            variant="secondary"
            className="shrink-0"
            loading={isExporting}
            onClick={() => void exportAppDsl({ appId: app.id, appName: app.name })}
          >
            {t(($) => $['operation.export'], { ns: 'common' })}
          </Button>
        )}
      </header>
      <div className="flex grow flex-col items-center justify-center gap-4 px-4 pb-20 text-center">
        <span
          aria-hidden
          className="flex size-14 shrink-0 items-center justify-center rounded-xl bg-background-default-dimmed shadow-xs shadow-shadow-shadow-4"
        >
          <span className="i-ri-lock-line size-6 text-text-tertiary" />
        </span>
        <h1 className="text-2xl/7 font-semibold text-text-primary">
          {t(($) => $['studio.planLocked.title'], { ns: 'app' })}
        </h1>
        <p className="max-w-115 text-sm/5.5 text-text-tertiary">
          {t(($) => $['studio.planLocked.detailsDescription'], { ns: 'app' })}
        </p>
        <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
          <Link href="/apps" className={buttonVariants({ variant: 'secondary' })}>
            {t(($) => $['studio.planLocked.backToStudio'], { ns: 'app' })}
          </Link>
          {canUpgrade && <UpgradeBtn size="custom" isShort className="h-8 rounded-lg px-2" />}
        </div>
      </div>
    </div>
  )
}
