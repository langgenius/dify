import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { SkeletonRectangle, SkeletonRow } from '@/app/components/base/skeleton'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'

const appListClassName =
  'divide-y divide-divider-subtle overflow-hidden rounded-xl border border-divider-regular'

export function ExternalAgentUsedInApps({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster', 'app', 'common'])
  const references = useQuery(
    consoleQuery.externalAgents.byAgentId.references.get.queryOptions({
      input: { params: { agent_id: agentId } },
    }),
  )
  const apps = references.data?.apps ?? []
  return (
    <section>
      <h2 className="flex items-center gap-2 pb-2 body-lg-regular leading-6 font-medium text-text-secondary">
        {t(($) => $['external.overview.usedInApps'])}
        {references.data && (
          <span className="system-sm-regular text-text-quaternary">{apps.length}</span>
        )}
      </h2>
      {references.isError && (
        <Alert type="error">
          <AlertTitle>{t(($) => $['errorBoundary.title'], { ns: 'common' })}</AlertTitle>
          <AlertActions>
            <Button
              variant="secondary"
              size="small"
              loading={references.isFetching}
              onClick={() => void references.refetch()}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </AlertActions>
        </Alert>
      )}
      {references.isPending ? (
        <>
          <span role="status" className="sr-only">
            {t(($) => $.loading, { ns: 'common' })}
          </span>
          <div aria-hidden className={appListClassName}>
            {[1, 2].map((row) => (
              <SkeletonRow key={row} className="min-h-15.5 gap-2.5 px-4 py-3">
                <SkeletonRectangle className="my-0 size-8 shrink-0 rounded-lg" />
                <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                  <SkeletonRectangle className="my-0 h-3 w-28 max-w-full rounded-sm" />
                  <SkeletonRectangle className="my-0 h-2.5 w-16 max-w-full rounded-sm" />
                </div>
              </SkeletonRow>
            ))}
          </div>
        </>
      ) : !references.data ? null : apps.length === 0 ? (
        <p className="rounded-[10px] bg-background-section p-3 text-center system-xs-regular text-text-tertiary">
          {t(($) => $['external.overview.emptyApps'])}
        </p>
      ) : (
        <ul className={appListClassName}>
          {apps.map((app) => (
            <li key={app.app_id}>
              <Link
                href={`/app/${encodeURIComponent(app.app_id)}/overview`}
                className="flex items-center gap-2.5 px-4 py-3 hover:bg-background-default-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              >
                <AppIcon
                  size="small"
                  icon={{
                    icon_type: app.icon_type ?? null,
                    icon: app.icon ?? null,
                    icon_background: app.icon_background ?? null,
                    icon_url: app.icon_url ?? null,
                  }}
                  fallback={{ content: app.mode === 'workflow' ? '🔄' : '💬' }}
                />
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="system-md-semibold wrap-break-word text-text-primary">
                    {app.name}
                  </span>
                  <span className="system-xs-regular text-text-tertiary">
                    {app.mode === 'workflow'
                      ? t(($) => $['types.workflow'], { ns: 'app' })
                      : t(($) => $['types.advanced'], { ns: 'app' })}
                  </span>
                </span>
                <span
                  aria-hidden
                  className="i-ri-arrow-right-line size-4 shrink-0 text-text-tertiary rtl:rotate-180"
                />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
