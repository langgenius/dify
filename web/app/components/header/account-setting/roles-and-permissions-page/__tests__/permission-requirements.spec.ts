import { findMissingRequirement } from '../permission-requirements'

const grantableKeys = ['app.acl.preview', 'app.acl.edit', 'skill.view', 'skill.edit']

it.each([
  { title: 'a new permission', savedKeys: [], keys: ['skill.edit'], requiredKey: 'skill.view' },
  {
    title: 'a requirement that was cleared',
    savedKeys: ['skill.edit', 'skill.view'],
    keys: ['skill.edit'],
    requiredKey: 'skill.view',
  },
  {
    title: 'the permission selected last',
    savedKeys: [],
    keys: ['skill.edit', 'app.acl.edit'],
    requiredKey: 'app.acl.preview',
  },
  {
    title: 'nothing for a gap that was saved before',
    savedKeys: ['skill.edit'],
    keys: ['skill.edit'],
    requiredKey: undefined,
  },
  {
    title: 'nothing that cannot be granted',
    savedKeys: [],
    keys: ['billing.manage'],
    requiredKey: undefined,
  },
])('reports $title', ({ savedKeys, keys, requiredKey }) => {
  expect(
    findMissingRequirement(new Set(keys), { savedKeys, grantableKeys, needsPreview: true })
      ?.requiredKey,
  ).toBe(requiredKey)
})
