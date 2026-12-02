import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useEffect } from 'react'
import { useSelectOrDelete } from '../../hooks'
import { hasRegisteredNodeType } from '../../utils'
import { DELETE_LAST_RUN_COMMAND, LAST_RUN_BLOCK_NODE_TYPE } from './commands'

type Props = Readonly<{
  nodeKey: string
}>

const LastRunBlockComponent: FC<Props> = ({ nodeKey }) => {
  const [editor] = useLexicalComposerContext()
  const [ref, isSelected] = useSelectOrDelete(nodeKey, DELETE_LAST_RUN_COMMAND)

  useEffect(() => {
    if (!hasRegisteredNodeType(editor, LAST_RUN_BLOCK_NODE_TYPE))
      throw new Error('WorkflowVariableBlockPlugin: WorkflowVariableBlock not registered on editor')
  }, [editor])

  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Decorator token isolates clicks from outer wrappers while Lexical useSelectOrDelete handles DOM selection.
    <div
      className={cn(
        'group/wrap relative mx-0.5 flex h-4.5 items-center rounded-[5px] border ps-0.5 pe-0.75 text-text-accent select-none hover:border-state-accent-solid hover:bg-state-accent-hover',
        isSelected
          ? 'border-state-accent-solid bg-state-accent-hover'
          : 'border-components-panel-border-subtle bg-components-badge-white-to-dark',
      )}
      onClick={(e) => {
        e.stopPropagation()
      }}
      ref={ref}
    >
      <span
        aria-hidden
        className="me-0.5 i-custom-vender-solid-development-variable-02 h-3.5 w-3.5"
      />
      <div className="text-xs font-medium">last_run</div>
    </div>
  )
}

export default LastRunBlockComponent
