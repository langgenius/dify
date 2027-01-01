import { isPlainObject } from 'es-toolkit/predicate'
import { atom } from 'jotai'
import { atomWithLazy } from 'jotai/utils'
import { createSessionStorageItem, createStorageItemFamily } from '@/utils/storage'
import { documentDetailDocumentIdAtom, documentDetailKnowledgeSpaceIdAtom } from './inputs'

type SubmittedReindex = {
  taskId: string
}

const isSubmittedReindex = (stored: unknown): stored is SubmittedReindex =>
  isPlainObject(stored) && typeof stored.taskId === 'string'

const submittedReindexFamily = createStorageItemFamily((documentKey: string) => {
  const storage = createSessionStorageItem(`dify-new-rag-reindex:${documentKey}`, {
    is: isSubmittedReindex,
  })
  const valueAtom = atomWithLazy(() => storage.get())
  valueAtom.onMount = (setValue) => {
    const sync = () => setValue(storage.get())
    sync()
    return storage.subscribe(sync)
  }
  return { storage, valueAtom }
})

const currentSubmittedReindexAtom = atom((get) =>
  submittedReindexFamily(
    `${get(documentDetailKnowledgeSpaceIdAtom)}:${get(documentDetailDocumentIdAtom)}`,
  ),
)

/** The reindex this tab submitted, until its job ends. It survives leaving or reloading the page. */
export const submittedReindexAtom = atom((get) => get(get(currentSubmittedReindexAtom).valueAtom))

export const recordSubmittedReindexAtom = atom(null, (get, _set, taskId: string) =>
  get(currentSubmittedReindexAtom).storage.set({ taskId }),
)

/** Clears this task's record and keeps a newer submission. */
export const clearSubmittedReindexAtom = atom(null, (get, _set, taskId: string) => {
  const { storage } = get(currentSubmittedReindexAtom)
  if (storage.get()?.taskId === taskId) storage.reset()
})
