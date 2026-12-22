import { agent } from '@dify/contracts/api/console/agent/orpc.gen'
import { apps } from '@dify/contracts/api/console/apps/orpc.gen'
import { describe, expect, it } from 'vite-plus/test'

describe('generated sandbox contracts', () => {
  it.each([
    ['Agent sandbox', agent.byAgentId.sandbox],
    ['App sandbox', apps.byAppId.workflowRuns.byWorkflowRunId.agentNodes.byNodeId.sandbox],
  ])('exposes the %s file operations', (_, sandbox) => {
    expect(sandbox.files.get).toBeDefined()
    expect(sandbox.files.read.get).toBeDefined()
    expect(sandbox.files.download.post).toBeDefined()
    expect('upload' in sandbox.files).toBe(false)
  })
})
