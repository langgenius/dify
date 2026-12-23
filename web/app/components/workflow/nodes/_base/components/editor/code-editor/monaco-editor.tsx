'use client'
import type { EditorProps } from '@monaco-editor/react'
import Editor, { loader } from '@monaco-editor/react'
import { basePath } from '@/utils/var'
import { MonacoEditorSkeleton } from './monaco-editor-skeleton'

// load file from local instead of cdn https://github.com/suren-atoyan/monaco-react/issues/482
if (typeof window !== 'undefined')
  loader.config({ paths: { vs: `${window.location.origin}${basePath}/vs` } })

function MonacoEditor({ loading, ...props }: EditorProps) {
  return <Editor loading={loading ?? <MonacoEditorSkeleton isEmpty={!props.value} />} {...props} />
}

export default MonacoEditor
