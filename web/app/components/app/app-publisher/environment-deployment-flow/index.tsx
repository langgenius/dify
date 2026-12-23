'use client'

import type { EnvironmentDeployment } from '@dify/contracts/enterprise-app-deploy/types.gen'
import type { ReactNode } from 'react'
import type { DeploymentVersion } from '@/app/components/app/deploy/utils/version'
import { useAtomValue, useSetAtom } from 'jotai'
import { useTranslation } from 'react-i18next'
import { EnvironmentDeploymentFlow } from '@/app/components/app/deploy/shared/environment-deployment-flow'
import { SuspensionNotice } from '@/app/components/app/deploy/shared/suspension-notice'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import {
  publisherEnvironmentDeploymentPollingAtom,
  startPublisherEnvironmentDeploymentPollingAtom,
} from '../state'
import { PublisherEnvironmentActionsSection } from './actions-section'
import { PublisherEnvironmentSummarySection } from './summary-section'

type PublisherEnvironmentFlowProps = {
  appId?: string
  canViewAccessPoint: boolean
  deployment?: EnvironmentDeployment
  environmentId: string
  environmentName: string
  environmentTabs: ReactNode
  isEnvironmentInUse: boolean
  isDeploymentError: boolean
  isDeploymentLoading: boolean
  latestVersion?: DeploymentVersion | null
  onConfigurationOpenChange?: (open: boolean) => void
  onGoToPublish: () => void
}

export function PublisherEnvironmentFlow({
  appId,
  canViewAccessPoint,
  deployment,
  environmentId,
  environmentName,
  environmentTabs,
  isEnvironmentInUse,
  isDeploymentError,
  isDeploymentLoading,
  latestVersion,
  onConfigurationOpenChange,
  onGoToPublish,
}: PublisherEnvironmentFlowProps) {
  const { t } = useTranslation(['deployments'])
  const deploymentPolling = useAtomValue(publisherEnvironmentDeploymentPollingAtom)
  const startDeploymentPolling = useSetAtom(startPublisherEnvironmentDeploymentPollingAtom)

  if (isDeploymentLoading || (isDeploymentError && !deployment)) {
    return (
      <div aria-busy={isDeploymentLoading} className="flex min-h-40 flex-col gap-3 p-4">
        {environmentTabs}
        {isDeploymentLoading ? (
          <LoadingPlaceholder className="flex-1" />
        ) : (
          <div
            role="alert"
            className="flex flex-1 items-center justify-center system-sm-regular text-text-tertiary"
          >
            {t(($) => $['common.loadFailed'], { ns: 'deployments' })}
          </div>
        )}
      </div>
    )
  }

  return (
    <EnvironmentDeploymentFlow
      appId={appId}
      deployment={deployment}
      disabled={deploymentPolling?.environmentId === environmentId}
      environmentId={environmentId}
      environmentName={environmentName}
      onConfigurationOpenChange={onConfigurationOpenChange}
      onDeploymentStarted={(operationId) => {
        startDeploymentPolling({ environmentId, operationId })
      }}
    >
      {({ deploymentActionsDisabled, deployVersion, showVersionSelection }) => (
        <div>
          <PublisherEnvironmentSummarySection
            deployment={deployment}
            deploymentActionsDisabled={deploymentActionsDisabled}
            environmentTabs={environmentTabs}
            isEnvironmentInUse={isEnvironmentInUse}
            latestVersion={latestVersion}
            suspensionNotice={
              <SuspensionNotice
                appId={appId}
                environmentId={environmentId}
                enabled={isEnvironmentInUse || Boolean(deployment)}
              />
            }
            onDeployLatest={() => {
              if (latestVersion) deployVersion(latestVersion)
            }}
            onDeployOtherVersion={showVersionSelection}
            onGoToPublish={onGoToPublish}
            onShowAllVersions={showVersionSelection}
          />
          <PublisherEnvironmentActionsSection
            appId={appId}
            canViewAccessPoint={canViewAccessPoint}
            deployment={deployment}
            environmentId={environmentId}
          />
        </div>
      )}
    </EnvironmentDeploymentFlow>
  )
}
