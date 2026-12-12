'use client'

import type { NonDatasetEvaluationResourceType } from './types'
import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import Link from '@/next/link'
import EvaluationPreviewLayout from './preview-layout'

type EvaluationUnpublishedPreviewProps = {
  resourceType: NonDatasetEvaluationResourceType
  resourceId: string
}

/**
 * The empty Evaluation page for a workflow, snippet, or agent that has never been published.
 * Evaluation runs on the published version, so it shows an in-page info Alert linking back to the
 * editor inside the read-only preview of the page.
 */
const EvaluationUnpublishedPreview = ({
  resourceType,
  resourceId,
}: EvaluationUnpublishedPreviewProps) => {
  const { t } = useTranslation(['evaluation'])
  const targetConfig = {
    apps: {
      href: `/app/${resourceId}/workflow`,
      title: t(($) => $['unpublishedPreview.apps.title']),
      description: t(($) => $['unpublishedPreview.apps.description']),
      actionLabel: t(($) => $['unpublishedPreview.goToOrchestrate']),
    },
    snippets: {
      href: `/snippets/${resourceId}/orchestrate`,
      title: t(($) => $['unpublishedPreview.snippets.title']),
      description: t(($) => $['unpublishedPreview.snippets.description']),
      actionLabel: t(($) => $['unpublishedPreview.goToOrchestrate']),
    },
    agents: {
      href: `/agents/${resourceId}/configure`,
      title: t(($) => $['unpublishedPreview.agents.title']),
      description: t(($) => $['unpublishedPreview.agents.description']),
      actionLabel: t(($) => $['unpublishedPreview.goToConfigure']),
    },
  }[resourceType]

  return (
    <EvaluationPreviewLayout
      resourceType={resourceType}
      notice={
        <Alert type="info" className="mt-4 xl:max-w-175">
          <AlertTitle>{targetConfig.title}</AlertTitle>
          <AlertDescription>{targetConfig.description}</AlertDescription>
          <AlertActions>
            <Link
              href={targetConfig.href}
              className={buttonVariants({
                variant: 'primary',
                size: 'small',
                className: 'gap-1',
              })}
            >
              {targetConfig.actionLabel}
              <span aria-hidden="true" className="i-ri-arrow-right-line size-3.5" />
            </Link>
          </AlertActions>
        </Alert>
      }
    />
  )
}

export default EvaluationUnpublishedPreview
