export type AgentPendingDraftRecord = { id: string; snapshot: string }

export type AgentPendingDraftStore = {
  load: (scope: string) => Promise<AgentPendingDraftRecord[]>
  save: (scope: string, id: string, snapshot: string) => Promise<void>
  acknowledge: (scope: string, records: ReadonlyMap<string, string>) => Promise<void>
}

type StoredDraft = AgentPendingDraftRecord & { scope: string }

const DATABASE_NAME = 'dify-agent-collaboration'
const STORE_NAME = 'pending-drafts'

function isStoredDraft(value: unknown): value is StoredDraft {
  if (!value || typeof value !== 'object') return false
  const record = value as Partial<StoredDraft>
  return (
    typeof record.scope === 'string' &&
    typeof record.id === 'string' &&
    typeof record.snapshot === 'string'
  )
}

function transactionDone(transaction: IDBTransaction) {
  return new Promise<void>((resolve, reject) => {
    transaction.oncomplete = () => resolve()
    transaction.onabort = () =>
      reject(transaction.error ?? new Error('Agent draft storage transaction aborted'))
    transaction.onerror = () =>
      reject(transaction.error ?? new Error('Agent draft storage transaction failed'))
  })
}

function requestResult<T>(request: IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('Agent draft storage request failed'))
  })
}

let singleton: AgentPendingDraftStore | undefined

/** Keep unacknowledged history per authenticated identity and tab, outside the shared draft. */
export function createAgentPendingDraftStore(): AgentPendingDraftStore | undefined {
  if (typeof indexedDB === 'undefined') return undefined
  if (singleton) return singleton
  let database: Promise<IDBDatabase> | undefined
  const open = () => {
    if (database) return database
    database = new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open(DATABASE_NAME, 1)
      request.onupgradeneeded = () => {
        const store = request.result.createObjectStore(STORE_NAME, { keyPath: ['scope', 'id'] })
        store.createIndex('scope', 'scope')
      }
      request.onsuccess = () => {
        const connection = request.result
        connection.onversionchange = () => {
          connection.close()
          database = undefined
        }
        resolve(connection)
      }
      request.onerror = () => {
        database = undefined
        reject(request.error ?? new Error('Agent draft storage unavailable'))
      }
    })
    return database
  }

  singleton = {
    async load(scope) {
      const connection = await open()
      const transaction = connection.transaction(STORE_NAME, 'readonly')
      const [records] = await Promise.all([
        requestResult<unknown[]>(transaction.objectStore(STORE_NAME).index('scope').getAll(scope)),
        transactionDone(transaction),
      ])
      return records
        .filter((record): record is StoredDraft => isStoredDraft(record) && record.scope === scope)
        .map(({ id, snapshot }) => ({ id, snapshot }))
    },
    async save(scope, id, snapshot) {
      const connection = await open()
      const transaction = connection.transaction(STORE_NAME, 'readwrite')
      const done = transactionDone(transaction)
      transaction.objectStore(STORE_NAME).put({ scope, id, snapshot } satisfies StoredDraft)
      await done
    },
    async acknowledge(scope, records) {
      const connection = await open()
      const transaction = connection.transaction(STORE_NAME, 'readwrite')
      const done = transactionDone(transaction)
      const store = transaction.objectStore(STORE_NAME)
      for (const [id, snapshot] of records) {
        const request = store.get([scope, id])
        request.onsuccess = () => {
          const current: unknown = request.result
          // ACK cannot erase edits written after the acknowledged snapshot was captured.
          if (
            isStoredDraft(current) &&
            current.scope === scope &&
            current.id === id &&
            current.snapshot === snapshot
          )
            store.delete([scope, id])
        }
      }
      await done
    },
  }
  return singleton
}
