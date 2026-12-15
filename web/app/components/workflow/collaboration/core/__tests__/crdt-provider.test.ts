import type { Socket } from 'socket.io-client'
import { decodeImportBlobMeta, LoroDoc, UndoManager } from 'loro-crdt'
import { CRDTProvider } from '../crdt-provider'
import { createSocket } from './test-socket'

const providers: CRDTProvider[] = []
afterEach(() => {
  providers.splice(0).forEach((provider) => provider.destroy())
  vi.restoreAllMocks()
})
const connect = (
  socket: Socket,
  doc: LoroDoc,
  onSnapshotImported?: () => void,
  shouldImportSnapshot?: () => boolean,
) => {
  const provider = new CRDTProvider(
    socket,
    doc,
    undefined,
    onSnapshotImported,
    shouldImportSnapshot,
  )
  providers.push(provider)
  return provider
}
const sourceDocument = () => {
  const doc = new LoroDoc()
  doc.getMap('nodes').set('node-1', { id: 'node-1', title: 'Remote title' })
  doc.commit()
  return doc
}

describe('CRDTProvider', () => {
  it('exports local changes that another document can apply', () => {
    const doc = new LoroDoc()
    const { socket, emit } = createSocket('provider')
    connect(socket, doc)
    doc.getMap('nodes').set('node-1', { id: 'node-1', title: 'Local title' })
    doc.commit()
    expect(emit).toHaveBeenCalledWith('graph_event', expect.any(Uint8Array), expect.any(Function))
    const peer = new LoroDoc()
    peer.import(emit.mock.lastCall![1])
    expect(peer.toJSON()).toEqual(doc.toJSON())
  })

  it('applies remote updates without echoing them to the socket', () => {
    const doc = new LoroDoc()
    const { socket, emit, receive } = createSocket('provider')
    connect(socket, doc)
    const source = sourceDocument()
    receive('graph_update', source.export({ mode: 'update' }))
    expect(doc.toJSON()).toEqual(source.toJSON())
    expect(emit).not.toHaveBeenCalled()
  })

  it('sends only new local operations after importing a snapshot, including undo and redo', () => {
    const doc = new LoroDoc()
    const { socket, emit, receive } = createSocket('provider')
    connect(socket, doc)
    const peer = sourceDocument()
    receive('graph_update', peer.export({ mode: 'snapshot' }))
    const history = new UndoManager(doc, { mergeInterval: 0 })

    const applyNextUpdate = (counter: number, expected: string) => {
      const update = emit.mock.calls[counter]![1]
      const meta = decodeImportBlobMeta(update, true)
      expect(meta.partialStartVersionVector.toJSON()).toEqual(new Map([[doc.peerIdStr, counter]]))
      peer.import(update)
      expect(peer.getMap('nodes').get('prompt')).toBe(expected)
    }

    doc.getMap('nodes').set('prompt', '输入')
    doc.commit()
    applyNextUpdate(0, '输入')
    doc.getMap('nodes').set('prompt', '输入完成')
    doc.commit()
    applyNextUpdate(1, '输入完成')
    history.undo()
    applyNextUpdate(2, '输入')
    history.redo()
    applyNextUpdate(3, '输入完成')
  })

  it('stops synchronizing in both directions after destroy', () => {
    const doc = new LoroDoc()
    const { socket, emit, receive } = createSocket('provider')
    const provider = connect(socket, doc)
    provider.destroy()
    doc.getMap('nodes').set('local-only', 'Local')
    doc.commit()
    receive('graph_update', sourceDocument().export({ mode: 'update' }))
    expect(emit).not.toHaveBeenCalled()
    expect(doc.getMap('nodes').toJSON()).toEqual({ 'local-only': 'Local' })
  })

  it('does not queue local changes while disconnected', () => {
    const doc = new LoroDoc()
    const { socket, emit } = createSocket('provider', false)
    connect(socket, doc)
    doc.getMap('nodes').set('offline', 'Draft')
    doc.commit()
    expect(emit).not.toHaveBeenCalled()
  })

  it('retries a late rejection once without starting another join on a second 401', () => {
    const doc = new LoroDoc()
    const { socket, emit } = createSocket('provider')
    const rejoin = vi.fn()
    const provider = new CRDTProvider(socket, doc, rejoin)
    providers.push(provider)
    doc.getMap('nodes').set('prompt', 'AB')
    doc.commit()
    const [, update, reject] = emit.mock.calls[0]!
    provider.flushRejectedUpdates()
    reject(401)
    expect(emit).toHaveBeenLastCalledWith('graph_event', update, expect.any(Function))
    emit.mock.lastCall![2](401)
    expect(emit).toHaveBeenCalledTimes(2)
    expect(rejoin).not.toHaveBeenCalled()
  })

  it('discards rejected operations and outstanding acknowledgements on disconnect', () => {
    const doc = new LoroDoc()
    const { socket, emit, receive } = createSocket('provider')
    const rejoin = vi.fn()
    const provider = new CRDTProvider(socket, doc, rejoin)
    providers.push(provider)
    for (const prompt of ['AB', 'ABC']) {
      doc.getMap('nodes').set('prompt', prompt)
      doc.commit()
    }
    emit.mock.calls[0]![2](401)
    receive('disconnect')
    receive('connect')
    provider.flushRejectedUpdates()
    emit.mock.calls[1]![2](401)
    expect(emit).toHaveBeenCalledTimes(2)
    expect(rejoin).toHaveBeenCalledOnce()
  })

  function deliverSnapshotFallback(accept: boolean) {
    const doc = new LoroDoc()
    const { socket, receive } = createSocket('provider')
    const source = sourceDocument()
    const onSnapshotImported = vi.fn()
    connect(socket, doc, onSnapshotImported, () => accept)
    receive('graph_update', source.export({ mode: 'snapshot' }))
    return { doc, source, onSnapshotImported }
  }

  it('imports a snapshot fallback when accepted', () => {
    const { doc, source, onSnapshotImported } = deliverSnapshotFallback(true)
    expect(onSnapshotImported).toHaveBeenCalledOnce()
    expect(doc.toJSON()).toEqual(source.toJSON())
  })

  it('ignores a snapshot fallback when declined', () => {
    const { doc, onSnapshotImported } = deliverSnapshotFallback(false)
    expect(doc.getMap('nodes').toJSON()).toEqual({})
    expect(onSnapshotImported).not.toHaveBeenCalled()
  })

  it('continues applying valid updates after a corrupt message', () => {
    const doc = new LoroDoc()
    const { socket, receive } = createSocket('provider')
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    connect(socket, doc)
    receive('graph_update', new Uint8Array([1]))
    expect(errorSpy).toHaveBeenCalledWith(
      'Error importing graph update:',
      expect.stringContaining('Decode error'),
    )
    expect(doc.getMap('nodes').toJSON()).toEqual({})
    const source = sourceDocument()
    receive('graph_update', source.export({ mode: 'update' }))
    expect(doc.toJSON()).toEqual(source.toJSON())
  })
})
