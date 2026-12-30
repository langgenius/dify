import type { NodeProps } from 'reactflow'
import type { NoteNodeType } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useEffect, useEffectEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNodeDataUpdate } from '../hooks/use-node-data-update'
import { useNodesInteractions } from '../hooks/use-nodes-interactions'
import NodeResizer from '../nodes/_base/components/node-resizer'
import { useStore } from '../store/workflow'
import { THEME_MAP } from './constants'
import { useNote } from './hooks'
import { NoteEditorContextProvider } from './note-editor/context'
import NoteEditor from './note-editor/editor'
import NoteEditorToolbar from './note-editor/toolbar'

const Icon = () => {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18" fill="none">
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M12 9.75V6H13.5V9.75C13.5 11.8211 11.8211 13.5 9.75 13.5H6V12H9.75C10.9926 12 12 10.9926 12 9.75Z"
        fill="black"
        fillOpacity="0.16"
      />
    </svg>
  )
}

const NoteNode = ({ id, data }: NodeProps<NoteNodeType>) => {
  const { t } = useTranslation(['workflow'])
  const controlPromptEditorRerenderKey = useStore((s) => s.controlPromptEditorRerenderKey)
  const [nodeElement, setNodeElement] = useState<HTMLDivElement | null>(null)
  const theme = data.theme
  const { handleThemeChange, handleEditorChange, handleShowAuthorChange } = useNote(id)
  const { handleNodesCopy, handleNodesDuplicate, handleNodeDelete } = useNodesInteractions()
  const { handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()

  const handleDeselect = useEffectEvent(() => {
    handleNodeDataUpdateWithSyncDraft({ id, data: { selected: false } })
  })

  // NoteNode is a ReactFlow canvas node (not an overlay), so listen for outside clicks
  // only while selected to dismiss its floating toolbar and selection ring.
  useEffect(() => {
    if (!data.selected) return

    const handleDocumentClick = (event: MouseEvent) => {
      if (!nodeElement) return
      if (event.composedPath().includes(nodeElement)) return
      if (event.target instanceof Node && nodeElement.contains(event.target)) return
      handleDeselect()
    }

    document.addEventListener('click', handleDocumentClick)
    return () => {
      document.removeEventListener('click', handleDocumentClick)
    }
  }, [data.selected, nodeElement])

  return (
    <div
      className={cn(
        'group relative flex flex-col rounded-md border shadow-xs select-none hover:shadow-md',
        THEME_MAP[theme]!.bg,
        data.selected ? THEME_MAP[theme]!.border : 'border-black/5',
      )}
      style={{
        width: data.width,
        height: data.height,
      }}
      ref={setNodeElement}
    >
      <NoteEditorContextProvider
        key={controlPromptEditorRerenderKey}
        value={data.text}
        editable={!data._isTempNode}
      >
        <>
          {!data._isTempNode && (
            <NodeResizer
              nodeId={id}
              nodeData={data}
              icon={<Icon />}
              minWidth={240}
              minHeight={88}
            />
          )}
          <div
            className={cn('h-2 shrink-0 rounded-t-md opacity-50', THEME_MAP[theme]!.title)}
          ></div>
          {data.selected && !data._isTempNode && (
            <div className="pointer-events-auto absolute -top-10.25 left-1/2 z-40 -translate-x-1/2">
              <NoteEditorToolbar
                theme={theme}
                onThemeChange={handleThemeChange}
                onCopy={() => handleNodesCopy(id)}
                onDuplicate={() => handleNodesDuplicate(id)}
                onDelete={() => handleNodeDelete(id)}
                showAuthor={data.showAuthor}
                onShowAuthorChange={handleShowAuthorChange}
              />
            </div>
          )}
          <div className="grow overflow-y-auto px-3 py-2.5">
            <div className={cn('select-text', data.selected && 'nodrag nopan nowheel cursor-text')}>
              <NoteEditor
                containerElement={nodeElement}
                placeholder={t(($) => $['nodes.note.editor.placeholder'], { ns: 'workflow' })}
                onChange={handleEditorChange}
              />
            </div>
          </div>
          {data.showAuthor && (
            <div className="p-3 pt-0 text-xs text-text-tertiary">{data.author}</div>
          )}
        </>
      </NoteEditorContextProvider>
    </div>
  )
}

export default memo(NoteNode)
