import { cn } from '@langgenius/dify-ui/cn'
import { Kbd } from '@langgenius/dify-ui/kbd'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { $insertNodes, FOCUS_COMMAND } from 'lexical'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import Badge from '@/app/components/base/badge'
import { CustomTextNode } from '@/app/components/base/prompt-editor/plugins/custom-text/node'

type PlaceholderProps = {
  disableVariableInsertion?: boolean
  hideBadge?: boolean
}

const Placeholder = ({ disableVariableInsertion = false, hideBadge = false }: PlaceholderProps) => {
  const { t } = useTranslation(['workflow'])
  const [editor] = useLexicalComposerContext()

  const handleInsert = useCallback(
    (text: string) => {
      editor.update(() => {
        const textNode = new CustomTextNode(text)
        $insertNodes([textNode])
      })
      editor.dispatchCommand(FOCUS_COMMAND, undefined as any)
    },
    [editor],
  )

  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Empty-editor placeholder overlay forwards pointer clicks to focus the underlying Lexical textbox while its nested shortcut button handles keyboard activation.
    <div
      className={cn(
        'pointer-events-auto flex size-full cursor-text px-2',
        !hideBadge ? 'items-center' : 'items-start py-1',
      )}
      onClick={(e) => {
        e.stopPropagation()
        handleInsert('')
      }}
    >
      <div className="flex grow items-center">
        {t(($) => $['nodes.tool.insertPlaceholder1'], { ns: 'workflow' })}
        {!disableVariableInsertion && (
          <>
            <Kbd className="mx-0.5 text-text-placeholder">/</Kbd>
            <button
              type="button"
              className="rounded-xs border-0 bg-transparent p-0 system-sm-regular text-components-input-text-placeholder underline decoration-dotted decoration-auto underline-offset-auto hover:text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onMouseDown={(e) => {
                e.preventDefault()
                e.stopPropagation()
                handleInsert('/')
              }}
              onClick={(e) => {
                e.stopPropagation()
                if (e.detail === 0) handleInsert('/')
              }}
            >
              {t(($) => $['nodes.tool.insertPlaceholder2'], { ns: 'workflow' })}
            </button>
          </>
        )}
      </div>
      {!hideBadge && <Badge className="shrink-0" text="String" uppercase={false} />}
    </div>
  )
}

export default Placeholder
