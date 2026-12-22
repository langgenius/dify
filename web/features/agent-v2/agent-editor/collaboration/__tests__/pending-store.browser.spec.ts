import { createAgentPendingDraftStore } from '../pending-store'

const scopes: string[] = []

function scope(identity: string) {
  const value = `agent-collaboration-test:${crypto.randomUUID()}:${identity}`
  scopes.push(value)
  return value
}

function store() {
  const value = createAgentPendingDraftStore()
  if (!value) throw new Error('This contract requires native browser IndexedDB')
  return value
}

function nativeDatabase() {
  return new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('dify-agent-collaboration', 1)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('Failed to open IndexedDB'))
  })
}

function completed(transaction: IDBTransaction) {
  return new Promise<void>((resolve, reject) => {
    transaction.oncomplete = () => resolve()
    transaction.onabort = () =>
      reject(transaction.error ?? new Error('IndexedDB transaction failed'))
    transaction.onerror = () =>
      reject(transaction.error ?? new Error('IndexedDB transaction failed'))
  })
}

afterEach(async () => {
  if (!scopes.length) return
  const connection = await nativeDatabase()
  try {
    const transaction = connection.transaction('pending-drafts', 'readwrite')
    const done = completed(transaction)
    const index = transaction.objectStore('pending-drafts').index('scope')
    for (const identity of scopes) {
      const request = index.openCursor(identity)
      request.onsuccess = () => {
        const cursor = request.result
        if (cursor) {
          cursor.delete()
          cursor.continue()
        }
      }
    }
    await done
  } finally {
    connection.close()
    scopes.length = 0
  }
})

// Native IndexedDB transactions prove durable, identity-scoped recovery without a storage double.
it('only loads pending drafts belonging to the authenticated scope', async () => {
  const alice = scope('tenant-a:alice:agent')
  const bob = scope('tenant-a:bob:agent')
  const otherTenant = scope('tenant-b:alice:agent')
  const drafts = store()
  await Promise.all([
    drafts.save(alice, 'tab', 'alice-pending'),
    drafts.save(bob, 'tab', 'bob-pending'),
    drafts.save(otherTenant, 'tab', 'other-tenant-pending'),
  ])

  expect(await drafts.load(alice)).toEqual([{ id: 'tab', snapshot: 'alice-pending' }])
  expect(await drafts.load(bob)).toEqual([{ id: 'tab', snapshot: 'bob-pending' }])
  expect(await drafts.load(otherTenant)).toEqual([{ id: 'tab', snapshot: 'other-tenant-pending' }])
})

it('preserves two offline tabs independently when both write the same scope', async () => {
  const identity = scope('tenant:alice:agent')
  const drafts = store()
  await Promise.all([
    drafts.save(identity, 'tab-a', 'alice-a'),
    drafts.save(identity, 'tab-b', 'alice-b'),
  ])

  expect(await drafts.load(identity)).toEqual([
    { id: 'tab-a', snapshot: 'alice-a' },
    { id: 'tab-b', snapshot: 'alice-b' },
  ])
  expect(createAgentPendingDraftStore()).toBe(drafts)
})

it('keeps a newer edit when an acknowledgement carries an older captured snapshot', async () => {
  const identity = scope('tenant:alice:agent')
  const drafts = store()
  await drafts.save(identity, 'tab-a', 'captured')
  const captured = new Map((await drafts.load(identity)).map(({ id, snapshot }) => [id, snapshot]))
  await drafts.save(identity, 'tab-a', 'newer-edit')

  await drafts.acknowledge(identity, captured)

  expect(await drafts.load(identity)).toEqual([{ id: 'tab-a', snapshot: 'newer-edit' }])
})

it('acknowledges only captured records and retains a previously unknown offline tab', async () => {
  const identity = scope('tenant:alice:agent')
  const drafts = store()
  await drafts.save(identity, 'known-tab', 'delivered')
  const captured = new Map((await drafts.load(identity)).map(({ id, snapshot }) => [id, snapshot]))
  await drafts.save(identity, 'other-offline-tab', 'unsent')

  await drafts.acknowledge(identity, captured)

  expect(await drafts.load(identity)).toEqual([{ id: 'other-offline-tab', snapshot: 'unsent' }])
})

it('ignores malformed persisted records while retaining valid recovery data', async () => {
  const identity = scope('tenant:alice:agent')
  const drafts = store()
  await drafts.save(identity, 'valid-tab', 'valid-snapshot')
  const connection = await nativeDatabase()
  try {
    const transaction = connection.transaction('pending-drafts', 'readwrite')
    const done = completed(transaction)
    transaction
      .objectStore('pending-drafts')
      .put({ scope: identity, id: 'invalid-tab', snapshot: 123 })
    await done
  } finally {
    connection.close()
  }

  expect(await drafts.load(identity)).toEqual([{ id: 'valid-tab', snapshot: 'valid-snapshot' }])
})
