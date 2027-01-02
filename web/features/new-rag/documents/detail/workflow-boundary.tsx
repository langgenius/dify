import type { ReactNode } from 'react'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useHydrateAtoms } from 'jotai/utils'
import { useEffect } from 'react'
import { useKnowledgeSpace } from '../../space/context'
import {
  documentHasEditPermissionAtom,
  documentLatestTaskAtom,
  documentSubmittedJobMissingAtom,
  documentSubmittedJobTerminalAtom,
  reconcileDocumentTaskAtom,
  reconcileSubmittedDocumentJobAtom,
} from './state/workflow'

export function DocumentWorkflowBoundary({ children }: { children: ReactNode }) {
  const { space } = useKnowledgeSpace()
  const hasEditPermission = space.permission_keys.includes('knowledge_space_document_write')
  useHydrateAtoms([[documentHasEditPermissionAtom, hasEditPermission]], {
    dangerouslyForceHydrate: true,
  })

  const latestTask = useAtomValueRawSync(documentLatestTaskAtom)
  const submittedJobTerminal = useAtomValueRawSync(documentSubmittedJobTerminalAtom)
  const submittedJobMissing = useAtomValueRawSync(documentSubmittedJobMissingAtom)
  const reconcileTask = useSetAtom(reconcileDocumentTaskAtom)
  const reconcileSubmittedJob = useSetAtom(reconcileSubmittedDocumentJobAtom)

  useEffect(() => {
    void reconcileTask(latestTask)
  }, [latestTask, reconcileTask])

  useEffect(() => {
    if (submittedJobTerminal || submittedJobMissing) void reconcileSubmittedJob()
  }, [reconcileSubmittedJob, submittedJobMissing, submittedJobTerminal])

  return children
}
