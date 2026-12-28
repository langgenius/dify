import type { LexicalEditor } from 'lexical'
import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { $getRoot, $insertNodes } from 'lexical'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { textToEditorState } from '../utils'
import { CustomTextNode } from './custom-text/node'

export const PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER =
  'PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER'
export const PROMPT_EDITOR_INSERT_QUICKLY = 'PROMPT_EDITOR_INSERT_QUICKLY'

type UpdateBlockProps = {
  instanceId?: string
}

function EditorUpdates({
  editor,
  eventEmitter,
  instanceId,
}: UpdateBlockProps & {
  editor: LexicalEditor
  eventEmitter: EventEmitter<EventEmitterValue>
}) {
  eventEmitter.useSubscription((event) => {
    if (
      typeof event !== 'string' &&
      event.type === PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER &&
      event.instanceId === instanceId
    ) {
      const text = typeof event.payload === 'string' ? event.payload : ''
      const editorState = editor.parseEditorState(textToEditorState(text))
      editor.setEditorState(editorState)
      // Commit synchronously so both onChange reports fire before the emitter's caller writes its
      // own state. A deferred commit could report after that write from a stale render and undo it.
      editor.update(
        () => {
          $getRoot()
            .getAllTextNodes()
            .forEach((node) => {
              if (node instanceof CustomTextNode) node.markDirty()
            })
        },
        { discrete: true },
      )
    }
  })

  eventEmitter.useSubscription((event) => {
    if (
      typeof event !== 'string' &&
      event.type === PROMPT_EDITOR_INSERT_QUICKLY &&
      event.instanceId === instanceId
    ) {
      editor.focus()
      editor.update(() => {
        const textNode = new CustomTextNode('/')
        $insertNodes([textNode])
      })
    }
  })

  return null
}

const UpdateBlock = ({ instanceId }: UpdateBlockProps) => {
  const { eventEmitter } = useEventEmitterContextContext()
  const [editor] = useLexicalComposerContext()

  return (
    eventEmitter && (
      <EditorUpdates editor={editor} eventEmitter={eventEmitter} instanceId={instanceId} />
    )
  )
}

export default UpdateBlock
