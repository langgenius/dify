import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import { LoroDoc } from 'loro-crdt'
import { changeConfig, flattenConfig, readConfig } from '../document'

it('does not treat reordered model settings as an edit or overwrite a concurrent model change', () => {
  const doc = new LoroDoc()
  const original: AgentSoulConfig = {
    model: {
      plugin_id: 'provider',
      model: 'original',
      model_provider: 'provider',
      model_settings: { temperature: 0.5, nested: { enabled: true, limit: 3 } },
    },
    prompt: { system_prompt: 'Instructions' },
  }
  for (const [path, value] of Object.entries(flattenConfig(original)))
    doc.getMap('config').set(path, value)
  doc.getText('prompt').insert(0, 'Instructions')
  doc.commit()
  const reordered: AgentSoulConfig = {
    model: {
      model_provider: 'provider',
      model_settings: { nested: { limit: 3, enabled: true }, temperature: 0.5 },
      model: 'original',
      plugin_id: 'provider',
    },
    prompt: { system_prompt: 'Instructions' },
  }
  const version = doc.version().toJSON()
  changeConfig(doc, original, reordered)
  expect(doc.version().toJSON()).toEqual(version)
  doc
    .getMap('config')
    .set('/model', flattenConfig({ model: { ...original.model, model: 'remote' } })['/model']!)
  doc.commit()
  changeConfig(doc, original, { ...reordered, prompt: { system_prompt: 'Instructions!' } })
  expect(readConfig(doc).model?.model).toBe('remote')
  expect(readConfig(doc).prompt?.system_prompt).toBe('Instructions!')
  doc.free()
})
