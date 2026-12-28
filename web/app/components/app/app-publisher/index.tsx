import type { AppPublisherProps } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtom, useAtomValue } from 'jotai'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { permissionContextAtom } from '@/context/permission-state'
import { consoleQuery } from '@/service/console'
import { getAppACLCapabilities } from '@/utils/permission'
import { PublisherContent } from './publisher-content'
import { appPublisherOpenAtom, AppPublisherStateBoundary } from './state'

export function AppPublisher(props: AppPublisherProps) {
  const { t } = useTranslation(['workflow'] as const)
  return (
    <Suspense
      fallback={
        <Button variant="primary" className="py-2 ps-3 pe-2" disabled>
          {t(($) => $['common.publish'], { ns: 'workflow' })}
          <span className="i-ri-arrow-down-s-line size-4 text-components-button-primary-text" />
        </Button>
      }
    >
      <AppPublisherContent {...props} />
    </Suspense>
  )
}

function AppPublisherContent(props: AppPublisherProps) {
  const [open, setOpen] = useAtom(appPublisherOpenAtom)
  const { appId } = props
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const permissionContext = useAtomValue(permissionContextAtom)
  const { canDeploy, canViewAccessPoint } = getAppACLCapabilities(appDetail, permissionContext)
  const supportsMultiEnvironment =
    (appDetail.mode === 'workflow' || appDetail.mode === 'advanced-chat') && canDeploy

  return (
    <AppPublisherStateBoundary
      appId={appDetail.id}
      environmentQueryEnabled={supportsMultiEnvironment}
    >
      <PublisherContent
        {...props}
        appDetail={appDetail}
        canViewAccessPoint={canViewAccessPoint}
        open={open}
        supportsMultiEnvironment={supportsMultiEnvironment}
        onOpenStateChange={setOpen}
      />
    </AppPublisherStateBoundary>
  )
}
