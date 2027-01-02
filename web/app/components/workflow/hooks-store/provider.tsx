import type { Shape } from './store'
import { useEffect, useEffectEvent, useState } from 'react'
import { useStore } from 'reactflow'
import { createHooksStore, HooksStoreContext } from './store'

type HooksStoreContextProviderProps = Partial<Shape> & {
  children: React.ReactNode
}
export const HooksStoreContextProvider = ({
  children,
  ...restProps
}: HooksStoreContextProviderProps) => {
  const [store] = useState(() => createHooksStore(restProps))
  const d3Selection = useStore((s) => s.d3Selection)
  const d3Zoom = useStore((s) => s.d3Zoom)
  const {
    availableNodesMetaData,
    fileSettings,
    accessControl,
    doSyncWorkflowDraft,
    syncWorkflowDraftWhenPageClose,
  } = restProps

  const syncStoreProps = useEffectEvent(() => {
    store.getState().refreshAll(restProps)
  })

  useEffect(() => {
    if (d3Selection && d3Zoom) syncStoreProps()
  }, [d3Selection, d3Zoom])

  useEffect(() => {
    store.getState().refreshAll({
      ...(availableNodesMetaData && { availableNodesMetaData }),
      ...(accessControl && { accessControl }),
      ...(doSyncWorkflowDraft && { doSyncWorkflowDraft }),
      ...(syncWorkflowDraftWhenPageClose && { syncWorkflowDraftWhenPageClose }),
      fileSettings,
    })
  }, [
    availableNodesMetaData,
    fileSettings,
    accessControl,
    doSyncWorkflowDraft,
    syncWorkflowDraftWhenPageClose,
    store,
  ])

  return <HooksStoreContext value={store}>{children}</HooksStoreContext>
}
