import { Manager } from 'socket.io-client'

export const createSocket = (id: string, connected = true) => {
  const socket = new Manager('http://localhost', {
    autoConnect: false,
    reconnection: false,
  }).socket('/')
  socket.id = id
  socket.connected = connected
  const emit = vi.spyOn(socket, 'emit').mockReturnValue(socket)
  const receive = (event: string, ...args: unknown[]) => {
    if (event === 'connect') socket.connected = true
    if (event === 'disconnect') socket.connected = false
    for (const listener of socket.listeners(event)) listener(...args)
  }
  return { socket, emit, receive }
}
