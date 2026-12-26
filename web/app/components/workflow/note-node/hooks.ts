import type { EditorState } from 'lexical'
import type { NoteTheme } from './types'
import { useNodeDataUpdate } from '../hooks/use-node-data-update'
import { useWorkflowHistory, WorkflowHistoryEvent } from '../hooks/use-workflow-history'
import { useSetWorkflowNoteShowAuthor } from '../persistence/local-storage-options'

export const useNote = (id: string) => {
  const { handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const { saveStateToHistory } = useWorkflowHistory()
  const setShowAuthorStorage = useSetWorkflowNoteShowAuthor()

  const handleThemeChange = (theme: NoteTheme) => {
    handleNodeDataUpdateWithSyncDraft({ id, data: { theme } })
    saveStateToHistory(WorkflowHistoryEvent.NoteChange, { nodeId: id })
  }

  const handleEditorChange = (editorState: EditorState) => {
    if (!editorState?.isEmpty())
      handleNodeDataUpdateWithSyncDraft({ id, data: { text: JSON.stringify(editorState) } })
    else handleNodeDataUpdateWithSyncDraft({ id, data: { text: '' } })
  }

  const handleShowAuthorChange = (showAuthor: boolean) => {
    setShowAuthorStorage(String(showAuthor))
    handleNodeDataUpdateWithSyncDraft({ id, data: { showAuthor } })
    saveStateToHistory(WorkflowHistoryEvent.NoteChange, { nodeId: id })
  }

  return {
    handleThemeChange,
    handleEditorChange,
    handleShowAuthorChange,
  }
}
