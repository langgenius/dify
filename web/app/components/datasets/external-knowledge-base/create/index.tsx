'use client'

import type { CreateKnowledgeBaseReq } from './declarations'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import Link from '@/next/link'
import { useRouter } from '@/next/navigation'
import ExternalApiSelection from './ExternalApiSelection'
import InfoPanel from './InfoPanel'
import KnowledgeBaseInfo from './KnowledgeBaseInfo'
import RetrievalSettings from './RetrievalSettings'

type ExternalKnowledgeBaseCreateProps = {
  onConnect: (formValue: CreateKnowledgeBaseReq) => void
  loading: boolean
}

const ExternalKnowledgeBaseCreate: React.FC<ExternalKnowledgeBaseCreateProps> = ({
  onConnect,
  loading,
}) => {
  const { t } = useTranslation(['common', 'dataset'])
  const docLink = useDocLink()
  const router = useRouter()
  const [formData, setFormData] = useState<CreateKnowledgeBaseReq>({
    name: '',
    description: '',
    external_knowledge_api_id: '',
    external_knowledge_id: '',
    external_retrieval_model: {
      top_k: 4,
      score_threshold: 0.5,
      score_threshold_enabled: false,
    },
    provider: 'external',
  })

  const navBackHandle = useCallback(() => {
    router.replace('/datasets')
  }, [router])

  const handleFormChange = (newData: CreateKnowledgeBaseReq) => {
    setFormData(newData)
  }

  const isFormValid =
    formData.name.trim() !== '' &&
    formData.external_knowledge_api_id !== '' &&
    formData.external_knowledge_id !== '' &&
    formData.external_retrieval_model.top_k !== undefined &&
    formData.external_retrieval_model.score_threshold !== undefined

  return (
    <div className="flex grow flex-col self-stretch rounded-t-2xl border-t border-effects-highlight bg-components-panel-bg">
      <div className="flex grow justify-center self-stretch">
        <div className="flex w-full max-w-240 flex-col items-center px-14 py-0">
          <div className="flex w-full max-w-160 grow flex-col items-center gap-4 pt-6 pb-8">
            <div className="relative flex flex-col items-center gap-0.5 self-stretch py-2">
              <div className="grow self-stretch system-xl-semibold text-text-primary">
                {t(($) => $.connectDataset, { ns: 'dataset' })}
              </div>
              <p className="system-sm-regular text-text-tertiary">
                <span>{t(($) => $['connectHelper.helper1'], { ns: 'dataset' })}</span>
                <span className="system-sm-medium text-text-secondary">
                  {t(($) => $['connectHelper.helper2'], { ns: 'dataset' })}
                </span>
                <span>{t(($) => $['connectHelper.helper3'], { ns: 'dataset' })}</span>
                <TextLink
                  className="self-stretch system-sm-regular"
                  href={docLink('/use-dify/knowledge/connect-external-knowledge-base')}
                  target="_blank"
                >
                  {t(($) => $['connectHelper.helper4'], { ns: 'dataset' })}
                </TextLink>
                <span>{t(($) => $['connectHelper.helper5'], { ns: 'dataset' })} </span>
              </p>
              <IconButton
                aria-label={t(($) => $['operation.back'], { ns: 'common' })}
                className="absolute -inset-s-11 top-1 rounded-full"
                variant="tertiary"
                size="lg"
                onClick={navBackHandle}
              >
                <span aria-hidden className="i-ri-arrow-left-line size-4 text-text-tertiary" />
              </IconButton>
            </div>
            <KnowledgeBaseInfo
              name={formData.name}
              description={formData.description ?? ''}
              onChange={(data) =>
                handleFormChange({
                  ...formData,
                  ...data,
                })
              }
            />
            <Separator className="my-2 h-[0.5px]" />
            <ExternalApiSelection
              external_knowledge_api_id={formData.external_knowledge_api_id}
              external_knowledge_id={formData.external_knowledge_id}
              onChange={(data) =>
                handleFormChange({
                  ...formData,
                  ...data,
                })
              }
            />
            <RetrievalSettings
              topK={formData.external_retrieval_model.top_k}
              scoreThreshold={formData.external_retrieval_model.score_threshold}
              scoreThresholdEnabled={formData.external_retrieval_model.score_threshold_enabled}
              onChange={(data) =>
                handleFormChange({
                  ...formData,
                  external_retrieval_model: {
                    ...formData.external_retrieval_model,
                    ...data,
                  },
                })
              }
            />
            <div className="flex items-center justify-end gap-2 self-stretch py-2">
              <Link href="/datasets" replace className={buttonVariants({ variant: 'secondary' })}>
                <div className="system-sm-medium text-components-button-secondary-text">
                  {t(($) => $['externalKnowledgeForm.cancel'], { ns: 'dataset' })}
                </div>
              </Link>
              <Button
                variant="primary"
                onClick={() => {
                  onConnect(formData)
                }}
                disabled={!isFormValid}
                loading={loading}
              >
                <div className="system-sm-medium text-components-button-primary-text">
                  {t(($) => $['externalKnowledgeForm.connect'], { ns: 'dataset' })}
                </div>
                <span
                  aria-hidden
                  className="i-ri-arrow-right-line size-4 text-components-button-primary-text"
                />
              </Button>
            </div>
          </div>
        </div>
        <InfoPanel />
      </div>
    </div>
  )
}

export default ExternalKnowledgeBaseCreate
