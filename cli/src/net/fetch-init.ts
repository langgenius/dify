import type { Dispatcher, RequestInit } from 'undici'

export type FetchInit = RequestInit & {
  tls?: { rejectUnauthorized: boolean }
  unix?: string
}

export type FetchInitOptions = Readonly<{
  insecure: boolean
  dispatcher?: Dispatcher
  unix?: string
}>

// Keep request options on the same undici version as our proxy/TLS dispatcher.
// Node 24 global fetch uses an older, incompatible dispatcher protocol.
export function buildFetchInit(base: RequestInit, opts: FetchInitOptions): FetchInit {
  const init: FetchInit = { ...base }
  // Bun replaces undici with its native fetch and ignores the dispatcher.
  // Keep its TLS and Unix-socket options alongside the dispatcher used by Node.
  if (opts.insecure) init.tls = { rejectUnauthorized: false }
  if (opts.unix !== undefined) init.unix = opts.unix
  if (opts.dispatcher !== undefined) init.dispatcher = opts.dispatcher
  return init
}
