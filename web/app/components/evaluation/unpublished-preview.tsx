'use client'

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
 * runs on the published version, so it asks for a publish and links back to the editor above a
 * read-only preview of the page.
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
    <div className="flex h-full min-h-0 flex-col bg-background-default">
      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-state-warning-active bg-state-warning-hover px-6 py-2.5">
        <span
          aria-hidden="true"
          className="i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary"
        />
        <p className="min-w-0 flex-1 system-sm-regular text-text-secondary">
          <span className="system-sm-semibold text-text-primary">{title}</span> {description}
        </p>
        <Link
          href={orchestrateHref}
          className={buttonVariants({ variant: 'secondary', size: 'small', className: 'gap-0.5' })}
        >
          {t(($) => $['unpublishedPreview.goToOrchestrate'])}
          <span aria-hidden="true" className="i-ri-arrow-right-line size-3.5" />
        </Link>
      </div>
      <div className="min-h-0 flex-1">
        <EvaluationPreviewLayout resourceType={resourceType} />
      </div>
    </div>
  )
}

export default EvaluationUnpublishedPreview
