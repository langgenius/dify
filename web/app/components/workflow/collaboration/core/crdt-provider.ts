'use client'

import type { LoroDoc } from 'loro-crdt'
import type { Socket } from 'socket.io-client'
import { decodeImportBlobMeta } from 'loro-crdt'
import { emitWithAuthGuard } from './websocket-manager'

export class CRDTProvider {
  private doc: LoroDoc
  private socket: Socket
  private onUnauthorized?: () => void
  private onSnapshotImported?: () => void
  private shouldImportSnapshot?: () => boolean
  private unsubscribeDoc?: () => void
  private rejectedUpdates: Uint8Array[] = []
  private joinEpoch = 0

  constructor(
    socket: Socket,
    doc: LoroDoc,
    onUnauthorized?: () => void,
    onSnapshotImported?: () => void,
    shouldImportSnapshot?: () => boolean,
  ) {
    this.socket = socket
    this.doc = doc
    this.onUnauthorized = onUnauthorized
    this.onSnapshotImported = onSnapshotImported
    this.shouldImportSnapshot = shouldImportSnapshot
    this.setupEventListeners()
  }

  private setupEventListeners(): void {
    this.unsubscribeDoc = this.doc.subscribeLocalUpdates((update) => {
      if (this.socket.connected) this.emitGraphUpdate(update)
    })

    this.socket.on('graph_update', this.handleGraphUpdate)
    this.socket.on('disconnect', this.destroy)
  }

  private emitGraphUpdate(update: Uint8Array, retry = false): void {
    const epoch = this.joinEpoch
    emitWithAuthGuard(this.socket, 'graph_event', update, {
      onUnauthorized: () => {
        if (!this.unsubscribeDoc || !this.socket.connected) return
        if (epoch !== this.joinEpoch) {
          this.emitGraphUpdate(update, true)
          return
        }
        this.rejectedUpdates.push(update)
        if (!retry) this.onUnauthorized?.()
      },
    })
  }

  flushRejectedUpdates(): void {
    this.joinEpoch++
    for (const update of this.rejectedUpdates.splice(0)) this.emitGraphUpdate(update, true)
  }

  private handleGraphUpdate = (updateData: Uint8Array): void => {
    try {
      const data = new Uint8Array(updateData)
      let isSnapshot = false
      try {
        const metadata = decodeImportBlobMeta(data, false)
        isSnapshot = metadata.mode === 'snapshot' || metadata.mode === 'outdated-snapshot'
      } catch {
        // Import remains backward compatible with payloads whose metadata cannot be decoded.
      }

      if (isSnapshot && this.shouldImportSnapshot?.() === false) return

      this.doc.import(data)
      if (isSnapshot) this.onSnapshotImported?.()
    } catch (error) {
      console.error('Error importing graph update:', error)
    }
  }

  destroy = (): void => {
    this.rejectedUpdates.length = 0
    this.unsubscribeDoc?.()
    this.unsubscribeDoc = undefined
    this.socket.off('graph_update', this.handleGraphUpdate)
    this.socket.off('disconnect', this.destroy)
  }
}
