'use client'
import type { CustomCollectionBackend } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import EditCustomToolModal from '@/app/components/tools/edit-custom-collection-modal'
import { useCanManageTools } from '@/app/components/tools/hooks/use-tool-permissions'
import { toCustomCollectionCreateBody } from '@/app/components/tools/utils/request-body'
import { reportRequestError } from '@/app/query-error-toast'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import CreateEntryCard from './create-entry-card'

type Props = {
  onRefreshData: () => void
  stepByStepTourTarget?: string
}

function useCustomToolCreateAction({ onRefreshData }: Props) {
  const canManageTools = useCanManageTools()
  const [isShowEditCustomCollectionModal, setIsShowEditCustomCollectionModal] = useState(false)
  const { mutateAsync: createCustomCollection } = useMutation(
    consoleQuery.workspaces.current.toolProvider.api.add.post.mutationOptions(),
  )

  const doCreateCustomToolCollection = async (data: CustomCollectionBackend) => {
    if (!canManageTools) return

    try {
      await createCustomCollection({ body: toCustomCollectionCreateBody(data) })
    } catch (error) {
      reportRequestError(error)
      return
    }
    setIsShowEditCustomCollectionModal(false)
    onRefreshData()
  }

  return {
    canManageTools,
    doCreateCustomToolCollection,
    isShowEditCustomCollectionModal,
    setIsShowEditCustomCollectionModal,
  }
}

export const NewCustomToolButton = ({ onRefreshData }: Props) => {
  const { t } = useTranslation(['tools'])
  const addSwaggerAPIAsToolLabel = t(($) => $.addSwaggerAPIAsTool, { ns: 'tools' })
  const {
    canManageTools,
    doCreateCustomToolCollection,
    isShowEditCustomCollectionModal,
    setIsShowEditCustomCollectionModal,
  } = useCustomToolCreateAction({ onRefreshData })

  if (!canManageTools) return null

  return (
    <>
      <Button
        variant="secondary"
        className="px-3!"
        onClick={() => setIsShowEditCustomCollectionModal(true)}
        title={addSwaggerAPIAsToolLabel}
      >
        <span aria-hidden className="i-ri-add-line size-4 shrink-0" />
        {addSwaggerAPIAsToolLabel}
      </Button>
      <EditCustomToolModal
        open={isShowEditCustomCollectionModal}
        payload={null}
        onHide={() => setIsShowEditCustomCollectionModal(false)}
        onAdd={(data) => void doCreateCustomToolCollection(data)}
      />
    </>
  )
}

const Contribute = ({ onRefreshData, stepByStepTourTarget }: Props) => {
  const { t } = useTranslation(['tools'])
  const docLink = useDocLink()
  const {
    canManageTools,
    doCreateCustomToolCollection,
    isShowEditCustomCollectionModal,
    setIsShowEditCustomCollectionModal,
  } = useCustomToolCreateAction({ onRefreshData })

  return (
    <>
      {canManageTools && (
        <CreateEntryCard
          className="min-w-0"
          title={t(($) => $.createSwaggerAPIAsTool, { ns: 'tools' })}
          linkText={t(($) => $.swaggerAPIAsToolTip, { ns: 'tools' })}
          linkUrl={docLink('/use-dify/workspace/tools#swagger-api')}
          onCreate={() => setIsShowEditCustomCollectionModal(true)}
          stepByStepTourTarget={stepByStepTourTarget}
        />
      )}
      <EditCustomToolModal
        open={isShowEditCustomCollectionModal}
        payload={null}
        onHide={() => setIsShowEditCustomCollectionModal(false)}
        onAdd={(data) => void doCreateCustomToolCollection(data)}
      />
    </>
  )
}
export default Contribute
