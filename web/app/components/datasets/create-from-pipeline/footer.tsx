import { Separator } from '@langgenius/dify-ui/separator'
import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import CreateFromDSLModal from './create-options/create-from-dsl-modal'
import { CreateFromDSLModalTab } from './create-options/create-from-dsl-modal/hooks/use-dsl-import'

const Footer = () => {
  const { t } = useTranslation(['datasetPipeline'])

  const [showImportModal, setShowImportModal] = useState(false)

  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const dslUrl = searchParams.get('remoteInstallUrl') || undefined

  const activeTab = useMemo(() => {
    if (dslUrl) return CreateFromDSLModalTab.FROM_URL

    return undefined
  }, [dslUrl])

  const openImportFromDSL = useCallback(() => {
    setShowImportModal(true)
  }, [])

  const onCloseImportModal = useCallback(() => {
    setShowImportModal(false)
    if (dslUrl) void navigate('/datasets/create-from-pipeline', { replace: true })
  }, [dslUrl, navigate])

  return (
    <div className="absolute inset-s-0 inset-e-0 bottom-0 flex flex-col gap-y-4 bg-knowledge-pipeline-creation-footer-bg px-16 pb-6 backdrop-blur-[6px]">
      <Separator orientation="horizontal" className="my-0 h-[0.5px] w-8" />
      <button
        type="button"
        className="flex items-center gap-x-3 system-md-medium text-text-accent"
        onClick={openImportFromDSL}
      >
        <span aria-hidden="true" className="i-ri-file-upload-line size-5" />
        <span>{t(($) => $['creation.importDSL'], { ns: 'datasetPipeline' })}</span>
      </button>
      <CreateFromDSLModal
        show={showImportModal}
        onClose={onCloseImportModal}
        activeTab={activeTab}
        dslUrl={dslUrl}
      />
    </div>
  )
}

export default memo(Footer)
