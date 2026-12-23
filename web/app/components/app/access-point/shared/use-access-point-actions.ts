'use client'

import type { AppSiteUpdatePayload } from '@dify/contracts/api/console/apps/types.gen'
import { useMutation } from '@tanstack/react-query'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { asyncRunSafe } from '@/utils'

export function useAccessPointActions(appId: string, canManageAccessPoint: boolean) {
  const { t } = useTranslation(['common'])
  const { mutateAsync: updateSiteConfig } = useMutation(
    consoleQuery.apps.byAppId.site.post.mutationOptions(),
  )
  const saveSiteConfig = useCallback(
    async (params: AppSiteUpdatePayload): Promise<boolean> => {
      if (!canManageAccessPoint) return false
      const [error] = await asyncRunSafe(
        updateSiteConfig({
          params: { app_id: appId },
          body: params,
        }),
      )
      // The mutation cache reports the failure.
      if (error) return false
      toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
      return true
    },
    [appId, canManageAccessPoint, t, updateSiteConfig],
  )

  return {
    saveSiteConfig,
  }
}
