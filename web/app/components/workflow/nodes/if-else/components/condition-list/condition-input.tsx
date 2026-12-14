import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import PromptEditor from '@/app/components/base/prompt-editor'
import { editorResourceKindAtom } from '@/app/components/workflow/editor-resource/state'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'

type ConditionInputProps = {
  disabled?: boolean
  value: string
  onChange: (value: string) => void
  nodesOutputVars: NodeOutPutVar[]
  availableNodes: Node[]
}
const ConditionInput = ({
  value,
  onChange,
  disabled,
  nodesOutputVars,
  availableNodes,
}: ConditionInputProps) => {
  const { t } = useTranslation(['workflow', 'workflowLogic'])
  const controlPromptEditorRerenderKey = useStore((s) => s.controlPromptEditorRerenderKey)
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const setShowInputFieldPanel = useStore((s) => s.setShowInputFieldPanel)

  return (
    <PromptEditor
      key={controlPromptEditorRerenderKey}
      compact
      value={value}
      placeholder={t(($) => $['nodes.ifElse.enterValue'], { ns: 'workflowLogic' })}
      placeholderClassName="truncate"
      workflowVariableBlock={{
        show: true,
        variables: nodesOutputVars || [],
        workflowNodesMap: availableNodes.reduce((acc, node) => {
          acc[node.id] = {
            title: node.data.title,
            type: node.data.type,
            width: node.width,
            height: node.height,
            position: node.position,
          }
          if (node.data.type === BlockEnum.Start) {
            acc.sys = {
              title: t(($) => $['blocks.start'], { ns: 'workflow' }),
              type: BlockEnum.Start,
            }
          }
          return acc
        }, {} as any),
        showManageInputField: resourceKind === 'knowledge-pipeline',
        onManageInputField: () => setShowInputFieldPanel?.(true),
      }}
      onChange={onChange}
      editable={!disabled}
    />
  )
}

export default ConditionInput
