import type { CreateKnowledgeBaseReq } from '@/app/components/datasets/external-knowledge-base/create/declarations'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import ExternalKnowledgeBaseCreate from '@/app/components/datasets/external-knowledge-base/create'
import { toast } from '@/app/notifications'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { throwError } from '@/utils/throw-error'

const ExternalKnowledgeBaseConnector = () => {
  const [loading, setLoading] = useState(false)
  const navigate = useNavigate()
  const { t } = useTranslation(['dataset', 'onboarding'])
  useDocumentTitle(
    t(($) => $['stepByStepTour.guides.knowledge.empty.connect.title'], { ns: 'onboarding' }),
  )

  // The handler reports the failure itself.
  const { mutateAsync: createExternalKnowledgeBase } = useMutation(
    consoleQuery.datasets.external.post.mutationOptions({ meta: { errorToast: false } }),
  )

  const handleConnect = async (formValue: CreateKnowledgeBaseReq) => {
    try {
      setLoading(true)
      const result = await createExternalKnowledgeBase({ body: formValue })
      if (result && result.id) {
        toast.success(t(($) => $['externalKnowledgeForm.connectedSuccess'], { ns: 'dataset' }))
        trackEvent('create_external_knowledge_base', {
          provider: formValue.provider,
          name: formValue.name,
        })
        void navigate(-1)
      } else {
        throwError(new Error('Failed to create external knowledge base'))
      }
    } catch (error) {
      console.error('Error creating external knowledge base:', error)
      toast.error(
        getErrorMessage(error) ??
          t(($) => $['externalKnowledgeForm.connectedFailed'], { ns: 'dataset' }),
      )
    }
    setLoading(false)
  }
  return <ExternalKnowledgeBaseCreate onConnect={handleConnect} loading={loading} />
}

export default ExternalKnowledgeBaseConnector
