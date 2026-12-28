import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import { consoleQuery } from '@dify/web-sdk/console'
import {
  currentWorkspaceAtom,
  getLangGeniusVersionInfo,
  systemFeaturesQueryOptions,
  userProfileQueryOptions,
} from '@dify/web-sdk/state'
import { ZENDESK_FIELD_IDS } from '@dify/web-sdk/utils'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useRef } from 'react'
import { zendeskRuntime } from './zendesk/runtime'

type ZendeskSyncState = {
  email?: string
  environment?: string
  version?: string
  workspaceId?: string
}

function syncZendeskField({
  fieldId,
  deploymentEdition,
  previousValue,
  setNextValue,
  value,
}: {
  fieldId: string | undefined
  deploymentEdition: DeploymentEdition
  previousValue: string | undefined
  setNextValue: (value: string) => void
  value: string
}) {
  if (deploymentEdition !== 'CLOUD' || !fieldId || !value || value === previousValue) return

  zendeskRuntime.setConversationFields(
    [
      {
        id: fieldId,
        value,
      },
    ],
    deploymentEdition,
  )
  setNextValue(value)
}

export function ZendeskConversationSync() {
  const { data: accountProfile } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => ({
      email: data.profile.email,
      meta: data.meta,
    }),
  })
  const { data: systemFeatures } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (data) => ({
      brandingEnabled: data.branding.enabled,
      deploymentEdition: data.deployment_edition,
    }),
  })
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: systemFeatures.deploymentEdition === 'CLOUD' && Boolean(ZENDESK_FIELD_IDS.PLAN),
      select: (data) => data.billing.subscription.plan,
    }),
  )
  useEffect(() => {
    if (systemFeatures.deploymentEdition !== 'CLOUD' || !plan || !ZENDESK_FIELD_IDS.PLAN) return
    zendeskRuntime.setConversationFields(
      [{ id: ZENDESK_FIELD_IDS.PLAN, value: `${plan}-plan` }],
      systemFeatures.deploymentEdition,
    )
  }, [plan, systemFeatures.deploymentEdition])

  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const { data: versionData } = useQuery(
    consoleQuery.version.get.queryOptions({
      input:
        !systemFeatures.brandingEnabled && accountProfile.meta.currentVersion
          ? {
              query: {
                current_version: accountProfile.meta.currentVersion,
              },
            }
          : skipToken,
    }),
  )
  const langGeniusVersionInfo = getLangGeniusVersionInfo({
    meta: accountProfile.meta,
    versionData,
  })
  const syncStateRef = useRef<ZendeskSyncState>({})

  useEffect(() => {
    const nextState = { ...syncStateRef.current }

    syncZendeskField({
      fieldId: ZENDESK_FIELD_IDS.ENVIRONMENT,
      deploymentEdition: systemFeatures.deploymentEdition,
      value: langGeniusVersionInfo.current_env.toLowerCase(),
      previousValue: syncStateRef.current.environment,
      setNextValue: (value) => {
        nextState.environment = value
      },
    })
    syncZendeskField({
      fieldId: ZENDESK_FIELD_IDS.VERSION,
      deploymentEdition: systemFeatures.deploymentEdition,
      value: langGeniusVersionInfo.version,
      previousValue: syncStateRef.current.version,
      setNextValue: (value) => {
        nextState.version = value
      },
    })
    syncZendeskField({
      fieldId: ZENDESK_FIELD_IDS.EMAIL,
      deploymentEdition: systemFeatures.deploymentEdition,
      value: accountProfile.email,
      previousValue: syncStateRef.current.email,
      setNextValue: (value) => {
        nextState.email = value
      },
    })
    syncZendeskField({
      fieldId: ZENDESK_FIELD_IDS.WORKSPACE_ID,
      deploymentEdition: systemFeatures.deploymentEdition,
      value: currentWorkspace.id,
      previousValue: syncStateRef.current.workspaceId,
      setNextValue: (value) => {
        nextState.workspaceId = value
      },
    })

    syncStateRef.current = nextState
  }, [accountProfile.email, currentWorkspace.id, langGeniusVersionInfo, systemFeatures])

  return null
}
