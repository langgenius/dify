import { describe, expect, it } from 'vite-plus/test'
import { extractApiReference } from '../extract'

describe('extractApiReference', { timeout: 60_000 }, () => {
  it('documents Dify props in full and folds inherited Base UI props', async () => {
    const [button] = await extractApiReference('button')
    expect(button?.name).toBe('Button')
    expect(button?.props.map((prop) => prop.name)).toEqual(['size', 'variant', 'tone', 'loading'])
    expect(button?.props.find((prop) => prop.name === 'tone')?.type).toBe(
      "'default' | 'destructive'",
    )
    expect(button?.inherited).toMatchObject({
      part: 'Button',
      url: 'https://base-ui.com/react/components/button',
    })
    expect(button?.inherited?.props).toEqual(expect.arrayContaining(['className', 'render']))
    expect(button?.inherited?.props).not.toContain('onClick')
  })

  it('lists the branches of a discriminated union', async () => {
    const [button] = await extractApiReference('button')
    expect(
      button?.combinations.map((combination) =>
        combination.props.map((prop) => `${prop.name}:${prop.type}`),
      ),
    ).toEqual([
      ["variant:'ghost' | 'primary' | 'secondary' | 'tertiary'", "tone:'default' | 'destructive'"],
      ["variant:'ghost-accent' | 'secondary-accent'", "tone:'default'"],
    ])
  })

  it('resolves direct aliases and composites to their Base UI parts', async () => {
    const parts = await extractApiReference('dialog')
    const portal = parts.find((part) => part.name === 'DialogPortal')
    expect(portal?.inherited?.part).toBe('Dialog.Portal')
    expect(portal?.inherited?.props).toContain('keepMounted')
    const content = parts.find((part) => part.name === 'DialogContent')
    expect(content?.props.map((prop) => prop.name)).toEqual(['children', 'backdropProps'])
    expect(content?.inherited?.part).toBe('Dialog.Popup')
    expect(content?.dataAttributes.map((attribute) => attribute.name)).toContain('data-nested')
    expect(content?.cssVariables.map((variable) => variable.name)).toEqual(['--nested-dialogs'])
  })

  it('collects CSS variables from every Base UI part a composite bundles', async () => {
    const parts = await extractApiReference('select')
    const content = parts.find((part) => part.name === 'SelectContent')
    expect(content?.cssVariables.map((variable) => variable.name)).toContain('--available-height')
  })

  it('leaves native element parts without inherited props', async () => {
    const parts = await extractApiReference('dialog')
    const body = parts.find((part) => part.name === 'DialogBody')
    expect(body).toMatchObject({ props: [], inherited: null })
  })
})
