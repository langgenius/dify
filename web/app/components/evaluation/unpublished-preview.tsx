'use client'

import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import Link from '@/next/link'
import EvaluationPreviewLayout from './preview-layout'

type EvaluationUnpublishedPreviewProps = {
  resourceType: 'apps' | 'snippets'
  resourceId: string
}

/**
 * The empty Evaluation page for a workflow or snippet that has never been published. Evaluation
 * runs on the published version, so it shows an in-page info Alert linking back to the editor
 * inside the read-only preview of the page.
 */
const EvaluationUnpublishedPreview = ({
  resourceType,
  resourceId,
}: EvaluationUnpublishedPreviewProps) => {
  const { t } = useTranslation(['evaluation'])
  const isApp = resourceType === 'apps'
  const orchestrateHref = isApp
    ? `/app/${resourceId}/workflow`
    : `/snippets/${resourceId}/orchestrate`
  const title = isApp
    ? t(($) => $['unpublishedPreview.apps.title'])
    : t(($) => $['unpublishedPreview.snippets.title'])
  const description = isApp
    ? t(($) => $['unpublishedPreview.apps.description'])
    : t(($) => $['unpublishedPreview.snippets.description'])

  return (
    <EvaluationPreviewLayout
      resourceType={resourceType}
      notice={
        <Alert type="info" className="mt-4 xl:max-w-175">
          <AlertTitle>{title}</AlertTitle>
          <AlertDescription>{description}</AlertDescription>
          <AlertActions>
            <Link
              href={orchestrateHref}
              className={buttonVariants({
                variant: 'primary',
                size: 'small',
                className: 'gap-1',
              })}
            >
              {t(($) => $['unpublishedPreview.goToOrchestrate'])}
              <span aria-hidden="true" className="i-ri-arrow-right-line size-3.5" />
            </Link>
          </AlertActions>
        </Alert>
      }
    />
  )
}

export default EvaluationUnpublishedPreview
