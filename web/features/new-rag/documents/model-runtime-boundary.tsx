'use client'

import { Dialog } from '@langgenius/dify-ui/dialog'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useLayoutEffect } from 'react'
import { KnowledgeModelSetupDialogContent } from '../components/knowledge-model-setup-dialog'
import { useKnowledgeModelSetupGuard } from '../use-knowledge-model-setup-guard'
import { documentsKnowledgeSpaceIdAtom } from './state/inputs'
import { documentModelReadyActionAtom } from './state/runtime'

export function DocumentModelRuntimeController() {
  const knowledgeSpaceId = useAtomValueRawSync(documentsKnowledgeSpaceIdAtom)
  const { configureModelSetup, dialogHandle, ensureModelReady } =
    useKnowledgeModelSetupGuard(knowledgeSpaceId)
  const setModelReadyAction = useSetAtom(documentModelReadyActionAtom)
  useLayoutEffect(() => {
    setModelReadyAction({ ensureModelReady })
  }, [ensureModelReady, setModelReadyAction])

  return (
    <Dialog handle={dialogHandle}>
      {({ payload }) => (
        <KnowledgeModelSetupDialogContent readiness={payload} onConfigure={configureModelSetup} />
      )}
    </Dialog>
  )
}
