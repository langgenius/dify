'use client'
import type { RefObject } from 'react'
import type { DeploymentDialogRequest } from '../../types'
import type { DeploymentVersion } from '../../utils/version'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogClose, DialogTitle } from '@langgenius/dify-ui/dialog'
import { Form } from '@langgenius/dify-ui/form'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useTranslation } from 'react-i18next'
import { SuspensionNotice } from '../suspension-notice'
import { DeploymentConfigurationContent } from './content'
import { useDeploymentConfigurationForm } from './use-deployment-configuration-form'
import { useDeploymentConfigurationQueries } from './use-deployment-configuration-queries'
import { useDeploymentConfigurationValues } from './use-deployment-configuration-values'

export function DeploymentConfiguration({
  appId,
  titleRef,
  disabled = false,
  embedded = false,
  invalidateAppEnvironmentsOnSuccess = true,
  request,
  version,
  onBack,
  onClose,
  onDeploymentStarted,
}: {
  appId?: string
  titleRef?: RefObject<HTMLHeadingElement | null>
  disabled?: boolean
  embedded?: boolean
  invalidateAppEnvironmentsOnSuccess?: boolean
  request: DeploymentDialogRequest
  version: DeploymentVersion
  onBack?: () => void
  onClose: () => void
  onDeploymentStarted?: (operationId: string) => void
}) {
  const { t } = useTranslation(['deployments'])
  const { t: tCommon } = useTranslation(['common'])
  const configurationValues = useDeploymentConfigurationValues()
  const queryState = useDeploymentConfigurationQueries({
    appId,
    environmentId: request.environmentId,
    workflowId: version.id,
  })
  const { canDeploy, clearFieldError, fieldErrors, formRef, handleSubmit, isDeploying } =
    useDeploymentConfigurationForm({
      appId,
      configurationValues,
      disabled,
      environmentId: request.environmentId,
      invalidateAppEnvironmentsOnSuccess,
      queryState,
      workflowId: version.id,
      onClose,
      onDeploymentStarted,
    })

  return (
    <Form
      ref={formRef}
      className="flex min-h-0 flex-1 flex-col"
      errors={fieldErrors}
      onSubmit={handleSubmit}
    >
      {!embedded && (
        <DialogClose
          render={
            <IconButton
              aria-label={tCommon(($) => $['operation.close'])}
              size="lg"
              className="absolute inset-e-5 top-5"
              type="button"
            >
              <span aria-hidden className="i-ri-close-line size-4" />
            </IconButton>
          }
        />
      )}
      <header className={cn('shrink-0', embedded ? 'px-3 pt-3.5 pb-1' : 'px-5 pe-14 pt-5 pb-1')}>
        {onBack && (
          <Button
            type="button"
            size="sm"
            variant="ghost-accent"
            className="-ms-1 h-6 gap-1 px-1 system-xs-semibold-uppercase"
            onClick={onBack}
          >
            <span aria-hidden className="i-ri-arrow-left-line size-4" />
            {tCommon(($) => $['operation.back'])}
          </Button>
        )}
        {embedded ? (
          <h2 className="mt-0.5 px-1 system-xl-semibold text-text-primary">
            {t(($) => $['studio.deployConfiguration'])}
          </h2>
        ) : (
          <div className="mt-0.5 px-1">
            <DialogTitle ref={titleRef} tabIndex={-1}>
              {t(($) => $['studio.deployConfiguration'])}
            </DialogTitle>
          </div>
        )}
      </header>
      <SuspensionNotice
        appId={appId}
        environmentId={request.environmentId}
        canDeploy={embedded}
        className={embedded ? 'px-4 pt-2' : 'px-6 pt-2'}
      />

      <DeploymentConfigurationContent
        compact={embedded}
        configurationValues={configurationValues}
        onConfigurationChange={clearFieldError}
        queryState={queryState}
        request={request}
        version={version}
      />

      <footer
        className={cn(
          'flex shrink-0 justify-end gap-2',
          embedded ? 'px-4 pt-2 pb-4' : 'px-6 pt-5 pb-6',
        )}
      >
        {embedded ? (
          <Button type="button" variant="secondary" onClick={onClose}>
            {tCommon(($) => $['operation.cancel'])}
          </Button>
        ) : (
          <DialogClose render={<Button type="button" variant="secondary" />}>
            {tCommon(($) => $['operation.cancel'])}
          </DialogClose>
        )}
        <Button type="submit" variant="primary" disabled={!canDeploy} loading={isDeploying}>
          {tCommon(($) => $['appMenus.deploy'])}
        </Button>
      </footer>
    </Form>
  )
}
