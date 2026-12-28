import { EventEmitter } from 'node:events'
import { PassThrough } from 'node:stream'
import { expect, it, vi } from 'vite-plus/test'
import { runCommand } from '../scripts/common.ts'

const { spawn } = vi.hoisted(() => ({ spawn: vi.fn() }))

vi.mock('node:child_process', () => ({ spawn }))

it('captures command output that arrives after the process exits', async () => {
  const stdout = new PassThrough()
  const stderr = new PassThrough()
  const child = Object.assign(new EventEmitter(), { stdout, stderr })
  spawn.mockReturnValueOnce(child)

  const result = runCommand({
    command: 'docker',
    args: ['compose', 'ps', '-q', 'db_postgres'],
    cwd: process.cwd(),
    stdio: 'pipe',
  })

  child.emit('exit', 0)
  stdout.end('postgres-container-id\n')
  stderr.end('compose warning\n')
  child.emit('close', 0)

  await expect(result).resolves.toEqual({
    exitCode: 0,
    stdout: 'postgres-container-id\n',
    stderr: 'compose warning\n',
  })
})
