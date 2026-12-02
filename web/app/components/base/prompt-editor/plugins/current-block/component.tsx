import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useEffect } from 'react'
import { GeneratorType } from '@/app/components/app/configuration/config/automatic/types'
import { useSelectOrDelete } from '../../hooks'
import { hasRegisteredNodeType } from '../../utils'
import { CURRENT_BLOCK_NODE_TYPE, DELETE_CURRENT_BLOCK_COMMAND } from './commands'

type CurrentBlockComponentProps = {
  nodeKey: string
  generatorType: GeneratorType
}

const CurrentBlockComponent: FC<CurrentBlockComponentProps> = ({ nodeKey, generatorType }) => {
  const [editor] = useLexicalComposerContext()
  const [ref, isSelected] = useSelectOrDelete(nodeKey, DELETE_CURRENT_BLOCK_COMMAND)

  const iconClassName =
    generatorType === GeneratorType.prompt
      ? 'i-custom-vender-line-general-magic-edit'
      : 'i-custom-vender-line-general-code-assistant'
  useEffect(() => {
    if (!hasRegisteredNodeType(editor, CURRENT_BLOCK_NODE_TYPE))
      throw new Error('WorkflowVariableBlockPlugin: WorkflowVariableBlock not registered on editor')
  }, [editor])

  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Decorator token isolates clicks from outer wrappers while Lexical useSelectOrDelete handles DOM selection.
    <div
      className={cn(
        'group/wrap relative mx-0.5 flex h-4.5 items-center rounded-[5px] border ps-0.5 pe-0.75 text-util-colors-violet-violet-600 select-none hover:border-state-accent-solid hover:bg-state-accent-hover',
        isSelected
          ? 'border-state-accent-solid bg-state-accent-hover'
          : 'border-components-panel-border-subtle bg-components-badge-white-to-dark',
      )}
      onClick={(e) => {
        e.stopPropagation()
      }}
      ref={ref}
    >
      <span aria-hidden className={cn(iconClassName, 'me-0.5 size-3.5')} />
      <div className="text-xs font-medium">
        {generatorType === GeneratorType.prompt ? 'current_prompt' : 'current_code'}
      </div>
    </div>
  )
}

export default CurrentBlockComponent
