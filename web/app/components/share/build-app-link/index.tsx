'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { trackWebAppEvent } from '@/app/components/base/amplitude/web-app-event'
import Link from '@/next/link'
import { webAppQuery } from '@/service/webapp'
import { getWebAppAuthSessionSnapshot, subscribeWebAppAuthSession } from '@/service/webapp-auth'

type BuildAppLinkProps = {
  entryPoint: 'web_app' | 'personal_apps'
  variant?: 'sidebar' | 'footer'
}

export default function BuildAppLink({ entryPoint, variant = 'sidebar' }: BuildAppLinkProps) {
  const { t } = useTranslation(['app'])
  const authSession = useSyncExternalStore(
    subscribeWebAppAuthSession,
    getWebAppAuthSessionSnapshot,
    () => 0,
  )
  const profile = useQuery(
    webAppQuery.account.profile.get.queryOptions({
      context: { authSession },
      meta: { errorToast: false },
      retry: false,
      gcTime: 0,
    }),
  )
  const features = useQuery(
    webAppQuery.systemFeatures.get.queryOptions({
      meta: { errorToast: false },
      retry: false,
      staleTime: Infinity,
    }),
  )
  const content = (
    <>
      {variant === 'sidebar' && <span aria-hidden className="i-ri-add-line size-4 shrink-0" />}
      <span className="min-w-0 flex-1 text-start wrap-anywhere">
        {t(($) => $['endUser.buildYourOwnApp'], { ns: 'app' })}
      </span>
      <span aria-hidden className="i-ri-arrow-right-up-line size-4 shrink-0" />
    </>
  )

  if (!profile.isSuccess || !features.data) return null

  const hasWorkspace = profile.data.has_tenant === true
  const href = `${features.data.console_web_url}${hasWorkspace ? '/' : '/create-workspace'}`

  return (
    <Link
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={() =>
        trackWebAppEvent('end_user_to_builder_cta', {
          entry_point: entryPoint,
          has_workspace: hasWorkspace,
        })
      }
      className={cn(
        'flex items-center gap-2 rounded-lg px-3 system-md-medium text-components-main-nav-nav-button-text hover:bg-components-main-nav-nav-button-bg-hover',
        variant === 'footer' ? 'min-h-7 min-w-0 py-1' : 'min-h-9 w-full py-2',
        'focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
      )}
    >
      {content}
    </Link>
  )
}
