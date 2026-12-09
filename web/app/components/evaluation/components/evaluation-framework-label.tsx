'use client'

import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { SelectLabel } from '@langgenius/dify-ui/select'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import DocLearnMoreLink from './doc-learn-more-link'

/**
 * The Evaluation Framework select header: label, required marker, and help. Render it inside the
 * `Select` it labels. The help stays usable when that select is disabled.
 */
const EvaluationFrameworkLabel = () => {
  const { t } = useTranslation(['evaluation'])
  // Base UI derives the label's own id from the trigger, so the infotip names itself by the text.
  const titleId = useId()

  return (
    // Match the judge model header beside it.
    <div className="flex min-h-6 items-center gap-1">
      <SelectLabel className="system-md-semibold text-text-primary">
        <span id={titleId}>{t(($) => $['judgeFramework.title'])}</span>
      </SelectLabel>
      <span aria-hidden="true" className="system-xs-regular text-text-destructive-secondary">
        *
      </span>
      <Infotip>
        <InfotipTrigger aria-labelledby={titleId} />
        <InfotipContent aria-labelledby={titleId} className="max-w-72">
          {t(($) => $['judgeFramework.description'])}{' '}
          <DocLearnMoreLink path="/use-dify/evaluate/metrics#choose-a-framework" />
        </InfotipContent>
      </Infotip>
    </div>
  )
}

export default EvaluationFrameworkLabel
