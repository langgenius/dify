import type { Node } from '../types'
import { memo } from 'react'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { CUSTOM_NODE } from '../constants'
import { getNodeCatalogType } from '../utils/node'
import BasePanel from './_base/components/workflow-panel'
import { lazyPanel } from './lazy-panel'
import { PanelComponentMap } from './panel-components'

const ExternalAgentPanel = lazyPanel(async () => {
  const { ExternalAgentWorkflowPreviewPanel } =
    await import('@/features/agent-v2/external-agent/workflow-preview/panel')
  return { default: ExternalAgentWorkflowPreviewPanel }
})

type PanelProps = {
  type: Node['type']
  id: Node['id']
  data: Node['data']
}
const Panel = memo((props: PanelProps) => {
  const nodeClass = props.type
  const nodeData = props.data
  if (nodeClass !== CUSTOM_NODE) return null

  if (isExternalAgentWorkflowPreviewData(nodeData))
    return (
      <BasePanel key={`${props.id}-external`} id={props.id} data={nodeData}>
        {() => <ExternalAgentPanel id={props.id} data={nodeData} />}
      </BasePanel>
    )

  const PanelComponent = PanelComponentMap[nodeData.type]!

  return (
    <BasePanel key={`${props.id}-${getNodeCatalogType(nodeData)}`} id={props.id} data={props.data}>
      {(panelProps) => <PanelComponent id={props.id} data={nodeData} panelProps={panelProps} />}
    </BasePanel>
  )
})

Panel.displayName = 'Panel'

export default Panel
