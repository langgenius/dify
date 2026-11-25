'use client'

import type { ReactNode } from 'react'
import type { EvaluationResourceType } from '@/app/components/evaluation/types'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import EvaluationUpgradePreview from '@/app/components/evaluation/upgrade-preview'
import { useRouter } from '@/next/navigation'
import { useEvaluationAccess } from './use-evaluation-access'

type EvaluationPlanGuardProps = {
  children: ReactNode
  fallbackHref: string
  /** Picks the sample shown when the workspace can unlock Evaluation by upgrading. */
  resourceType: EvaluationResourceType
}

const EvaluationPlanGuard = ({
  children,
  fallbackHref,
  resourceType,
}: EvaluationPlanGuardProps) => {
  const { t } = useTranslation(['common'])
  const router = useRouter()
  const { isReady, canAccess, requiresUpgrade } = useEvaluationAccess()
  const isUnavailable = isReady && !canAccess && !requiresUpgrade

  useEffect(() => {
    if (isUnavailable) router.replace(fallbackHref)
  }, [fallbackHref, isUnavailable, router])

  if (!isReady) {
    return (
      <div className="flex h-full items-center justify-center bg-background-body">
        <Spinner aria-label={t(($) => $.loading)} />
      </div>
    )
  }

  if (canAccess) return children

  if (requiresUpgrade) return <EvaluationUpgradePreview resourceType={resourceType} />

  return null
}

export default EvaluationPlanGuard
