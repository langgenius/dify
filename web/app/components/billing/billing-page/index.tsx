import { cn } from '@langgenius/dify-ui/cn'
import { usePrefetchQuery, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { deploymentEditionAtom, rbacEnabledAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { hasPermission } from '@/utils/permission'
import { getBillingErrorMessage } from '../billing-error'
import { BillingPermission } from '../permissions'
import { PlanComp, PlanLoading } from '../plan'

function BillingLinkError({ error }: { error: unknown }) {
  const { t } = useTranslation(['billing'])
  const describeRequestError = useRequestErrorDescriber()
  return getBillingErrorMessage(error, t, describeRequestError)
}

const Billing = () => {
  const { t } = useTranslation(['billing'])
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const isRbacEnabled = useAtomValue(rbacEnabledAtom)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManageBillingPortal = isRbacEnabled
    ? hasPermission(workspacePermissionKeys, BillingPermission.SubscriptionManage)
    : isCurrentWorkspaceManager
  usePrefetchQuery(
    consoleQuery.features.vectorSpace.get.queryOptions({ meta: { errorToast: false } }),
  )
  const billingQuery = useQuery(
    consoleQuery.billing.invoices.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD' && canManageBillingPortal,
      meta: { errorToast: false },
    }),
  )
  const billingUrl = billingQuery.data?.url

  return (
    <div>
      <div className="grid min-h-146.25">
        <Suspense fallback={<PlanLoading />}>
          <PlanComp loc="billing-page" />
        </Suspense>
      </div>
      {deploymentEdition === 'CLOUD' && canManageBillingPortal && (
        <a
          className={cn(
            'mt-3 flex w-full items-center justify-between rounded-xl bg-background-section-burn px-4 py-3 outline-hidden',
            billingUrl &&
              'hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          )}
          href={billingUrl}
          target={billingUrl ? '_blank' : undefined}
          rel={billingUrl ? 'noopener noreferrer' : undefined}
        >
          <div className="flex flex-col gap-0.5 text-start">
            <div className="system-md-semibold text-text-primary">
              {t(($) => $.viewBillingTitle, { ns: 'billing' })}
            </div>
            <div className="system-sm-regular text-text-secondary">
              {!billingUrl && billingQuery.isError ? (
                <Suspense fallback={null}>
                  <BillingLinkError error={billingQuery.error} />
                </Suspense>
              ) : (
                t(($) => $.viewBillingDescription, { ns: 'billing' })
              )}
            </div>
          </div>
          <span className="inline-flex h-8 w-24 items-center justify-center gap-0.5 rounded-lg bg-components-button-secondary-bg px-3 py-2 text-saas-dify-blue-accessible shadow-[0_1px_2px_rgba(9,9,11,0.05)] inset-ring-[0.5px] inset-ring-components-button-secondary-border backdrop-blur-[5px]">
            <span className="system-sm-medium leading-none">
              {t(($) => $.viewBillingAction, { ns: 'billing' })}
            </span>
            <span className="i-ri-arrow-right-up-line size-4" aria-hidden="true" />
          </span>
        </a>
      )}
    </div>
  )
}

export default memo(Billing)
