import type { AgentComposerAgentResponse } from '@dify/contracts/api/console/apps/types.gen'
import { zWorkflowAgentComposerResponse } from '@dify/contracts/api/console/apps/zod.gen'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { resetAutoAvatarGeneratorCache } from '@/app/components/base/auto-avatar/runtime'
import { SaveInlineAgentToRosterDialog } from '@/app/components/workflow/nodes/agent-v2/components/save-inline-agent-to-roster-dialog'
import { autoAvatarLibraryRoutes, browserEmojiCatalogRoutes } from '@/test/auto-avatar'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { DuplicateAgentDialog, EditAgentDialog } from './agent-dialog-harness'

const uploadedFileId = '00000000-0000-4000-8000-00000000e1e2'
const savedRosterAgentId = '00000000-0000-4000-8000-00000000e2e3'

const fake = setupFakeApi(() => ({
  routes: [...autoAvatarLibraryRoutes(), ...browserEmojiCatalogRoutes()],
  console: {
    files: {
      upload: {
        post: ({ body }) => ({
          id: uploadedFileId,
          name: body.file instanceof File ? body.file.name : 'agent-avatar.png',
          size: body.file.size,
        }),
      },
    },
    agent: {
      byAgentId: {
        put: ({ body }) =>
          createAgentFixture({
            id: TEST_AGENT_ID,
            name: body.name,
            description: body.description ?? '',
            role: body.role ?? '',
            icon_type: body.icon_type ?? 'emoji',
            icon: body.icon ?? '🧸',
            icon_background: body.icon_background ?? null,
          }),
        copy: {
          post: ({ body }) =>
            createAgentFixture({
              id: '00000000-0000-4000-8000-00000000e3e4',
              name: body.name ?? 'Agent',
              description: body.description ?? '',
              role: body.role ?? '',
              icon_type: body.icon_type ?? 'emoji',
              icon: body.icon ?? '🧸',
              icon_background: body.icon_background ?? null,
            }),
        },
      },
    },
    apps: {
      byAppId: {
        workflows: {
          draft: {
            nodes: {
              byNodeId: {
                agentComposer: {
                  saveToRoster: {
                    post: ({ body }) =>
                      zWorkflowAgentComposerResponse.parse({
                        variant: 'workflow',
                        agent_soul: { schema_version: 1, prompt: { system_prompt: 'Helpful' } },
                        node_job: {},
                        save_options: [],
                        soul_lock: { locked: false },
                        agent: {
                          id: savedRosterAgentId,
                          name: body.new_agent_name ?? 'Saved Agent',
                          description: body.description ?? '',
                          role: body.role ?? '',
                          icon_type: body.icon_type ?? 'emoji',
                          icon: body.icon ?? '🤖',
                          icon_background: body.icon_background ?? null,
                          scope: 'roster',
                          status: 'active',
                        },
                        binding: {
                          id: 'binding-1',
                          binding_type: 'roster_agent',
                          agent_id: savedRosterAgentId,
                          node_id: 'node-1',
                          workflow_id: 'workflow-1',
                          current_snapshot_id: 'snapshot-1',
                        },
                      }),
                  },
                },
              },
            },
          },
        },
      },
    },
  },
}))

const existingAgent = createAgentFixture({
  id: TEST_AGENT_ID,
  name: 'Research Agent',
  role: 'Research Assistant',
  description: 'Summarizes market materials.',
  icon_type: 'emoji',
  icon: '🧸',
  icon_background: '#F5F3FF',
})

const inlineAgent: AgentComposerAgentResponse = {
  active_config_snapshot_id: 'snapshot-1',
  description: 'Drafts tender clarifications.',
  icon: '🤖',
  icon_background: '#F5F3FF',
  icon_type: 'emoji',
  id: '00000000-0000-4000-8000-00000000e4e5',
  name: 'Inline Tender Agent',
  role: 'Tender Analyst',
  scope: 'workflow_only',
  status: 'active',
}

beforeEach(async () => {
  await page.viewport(1280, 900)
  resetAutoAvatarGeneratorCache()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('Existing-icon Agent dialogs auto-avatar integration', () => {
  it('EditAgentDialog preserves existing icon on text edits and enables Save + uploads PNG on Generate avatar', async () => {
    const { wrapper: Wrapper } = createConsoleQueryWrapper()
    function EditOwner() {
      const [open, setOpen] = useState(true)
      return <EditAgentDialog agent={existingAgent} open={open} onOpenChange={setOpen} />
    }
    await render(
      <Wrapper>
        <EditOwner />
      </Wrapper>,
    )

    const dialog = page.getByRole('dialog', { name: 'agentRoster.roster.editDialog.title' })
    const iconTrigger = dialog.getByRole('button', {
      name: 'agentRoster.roster.createForm.changeIcon',
    })
    const saveButton = dialog.getByRole('button', { name: 'common.operation.save' })
    await expect.element(saveButton).toBeDisabled()

    // Editing text while library routes are available must keep the existing emoji.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await dialog
        .getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' })
        .fill('Market Research Agent')
      await vi.advanceTimersByTimeAsync(300)
    } finally {
      vi.useRealTimers()
    }
    await expect.element(iconTrigger).toHaveTextContent('🧸')
    expect(iconTrigger.element().querySelector('img')).toBeNull()
    expect(fake.console.files.upload.post).not.toHaveBeenCalled()

    // Reset back to original name so hasTextChanges is false, proving hasIconChanges enables Save.
    await dialog
      .getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' })
      .fill('Research Agent')
    await expect.element(saveButton).toBeDisabled()

    await dialog.getByRole('button', { name: 'app.iconPicker.generateAvatar' }).click()
    await expect
      .poll(() => iconTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)
    await expect
      .element(dialog.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }))
      .toBeVisible()
    await expect.element(saveButton).toBeEnabled()

    // Hold upload to verify Escape cannot dismiss the dialog mid-upload.
    const pendingUpload = hold(fake.console.files.upload.post)
    await saveButton.click()
    await pendingUpload.arrived
    await userEvent.keyboard('{Escape}')
    await expect.element(dialog).toBeVisible()
    pendingUpload.resolve({ id: uploadedFileId, name: 'agent-avatar.png', size: 128 })

    await expect.element(dialog).not.toBeInTheDocument()
    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    expect(fake.console.agent.byAgentId.put).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: TEST_AGENT_ID },
      body: {
        name: 'Research Agent',
        role: 'Research Assistant',
        description: 'Summarizes market materials.',
        icon_type: 'image',
        icon: uploadedFileId,
        icon_background: undefined,
      },
    })
  })

  it('DuplicateAgentDialog preserves existing icon by default and uploads PNG when Generate avatar is clicked', async () => {
    const { wrapper: Wrapper } = createConsoleQueryWrapper()
    function DuplicateOwner() {
      const [open, setOpen] = useState(true)
      return <DuplicateAgentDialog agent={existingAgent} open={open} onOpenChange={setOpen} />
    }
    await render(
      <Wrapper>
        <DuplicateOwner />
      </Wrapper>,
    )

    const dialog = page.getByRole('dialog', { name: 'agentRoster.roster.duplicateDialog.title' })
    const iconTrigger = dialog.getByRole('button', {
      name: /^agentRoster\.roster\.duplicateForm\.changeIcon/,
    })

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await dialog
        .getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' })
        .fill('Research Agent v2')
      await vi.advanceTimersByTimeAsync(300)
    } finally {
      vi.useRealTimers()
    }
    await expect.element(iconTrigger).toHaveTextContent('🧸')
    expect(iconTrigger.element().querySelector('img')).toBeNull()

    await dialog.getByRole('button', { name: 'app.iconPicker.generateAvatar' }).click()
    await expect
      .poll(() => iconTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)
    await expect
      .element(dialog.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }))
      .toBeVisible()

    await dialog.getByRole('button', { name: 'common.operation.duplicate' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    expect(fake.console.agent.byAgentId.copy.post).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: TEST_AGENT_ID },
      body: {
        name: 'Research Agent v2',
        role: 'Research Assistant',
        description: 'Summarizes market materials.',
        icon_type: 'image',
        icon: uploadedFileId,
        icon_background: undefined,
      },
    })
  })

  it('SaveInlineAgentToRosterDialog preserves existing icon by default and uploads PNG on Generate avatar', async () => {
    const onSaved = vi.fn()
    const { wrapper: Wrapper } = createConsoleQueryWrapper()
    function SaveOwner() {
      const [open, setOpen] = useState(true)
      return (
        <SaveInlineAgentToRosterDialog
          resource={{
            kind: 'app',
            collaborationEnabled: false,
            appId: TEST_APP_ID,
            mode: 'workflow',
          }}
          initialAgent={inlineAgent}
          nodeId="node-1"
          open={open}
          onOpenChange={setOpen}
          onSaved={onSaved}
        />
      )
    }
    await render(
      <Wrapper>
        <SaveOwner />
      </Wrapper>,
    )

    const dialog = page.getByRole('dialog', {
      name: 'agentRoster.roster.saveToRosterDialog.title',
    })
    const iconTrigger = dialog.getByRole('button', {
      name: 'agentRoster.roster.saveToRosterForm.changeIcon',
    })

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await dialog
        .getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' })
        .fill('Roster Tender Agent')
      await vi.advanceTimersByTimeAsync(300)
    } finally {
      vi.useRealTimers()
    }
    await expect.element(iconTrigger).toHaveTextContent('🤖')
    expect(iconTrigger.element().querySelector('img')).toBeNull()

    await dialog.getByRole('button', { name: 'app.iconPicker.generateAvatar' }).click()
    await expect
      .poll(() => iconTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)
    await expect
      .element(dialog.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }))
      .toBeVisible()

    const pendingUpload = hold(fake.console.files.upload.post)
    await dialog.getByRole('button', { name: 'common.operation.save' }).click()
    await pendingUpload.arrived
    await userEvent.keyboard('{Escape}')
    await expect.element(dialog).toBeVisible()
    pendingUpload.resolve({ id: uploadedFileId, name: 'agent-avatar.png', size: 128 })

    await expect.poll(() => onSaved.mock.calls).toEqual([[savedRosterAgentId]])
    await expect.element(dialog).not.toBeInTheDocument()
    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    expect(
      fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post,
    ).toHaveBeenCalledExactlyOnceWith({
      params: {
        app_id: TEST_APP_ID,
        node_id: 'node-1',
      },
      body: {
        variant: 'workflow',
        save_strategy: 'save_to_roster',
        new_agent_name: 'Roster Tender Agent',
        role: 'Tender Analyst',
        description: 'Drafts tender clarifications.',
        icon_type: 'image',
        icon: uploadedFileId,
        icon_background: undefined,
      },
    })
  })
})
