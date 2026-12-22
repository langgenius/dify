const json = (kind) => ({
  schema: {
    type: 'object',
    required: ['kind'],
    properties: { kind: { const: kind } },
  },
})
const post = (content, required = true) => ({
  post: {
    requestBody: { required, content },
    responses: { 204: { description: 'Done' } },
  },
})
const binary = { type: 'string', format: 'binary' }

export const mediaSpec = {
  openapi: '3.1.0',
  paths: {
    '/wildcard': {
      get: { responses: { 200: { content: { '*/*': { schema: binary } } } } },
    },
    '/text-wildcard': {
      get: { responses: { 200: { content: { 'text/*': { schema: { type: 'string' } } } } } },
    },
    '/csv': {
      get: {
        responses: {
          200: { content: { 'text/csv': { schema: { $ref: '#/components/schemas/Binary' } } } },
          201: { content: { 'text/csv': { schema: { type: 'string' } } } },
        },
      },
    },
    '/csv-file': {
      get: { responses: { '2XX': { content: { 'text/csv': { schema: binary } } } } },
    },
    '/csv-composed': {
      get: {
        responses: {
          200: {
            content: {
              'text/csv': {
                schema: {
                  allOf: [{ $ref: '#/components/schemas/Binary' }, { description: 'CSV' }],
                },
              },
            },
          },
        },
      },
    },
    '/csv-type-array': {
      get: {
        responses: {
          200: { content: { 'text/csv': { schema: { type: ['string'], format: 'binary' } } } },
        },
      },
    },
    '/csv-nullable': {
      get: {
        responses: {
          200: {
            content: { 'text/csv': { schema: { type: ['string', 'null'], format: 'binary' } } },
          },
        },
      },
    },
    '/csv-range': {
      get: {
        responses: {
          '2XX': { content: { 'text/csv': { schema: binary } } },
          200: { content: { 'text/csv': { schema: { type: 'string' } } } },
        },
      },
    },
    '/csv-optional': {
      get: {
        responses: {
          200: { content: { 'text/csv': { schema: { oneOf: [binary, { type: 'string' }] } } } },
        },
      },
    },
    '/mixed': post({
      // Deliberately put vendor JSON first: the default must not depend on key order.
      'application/vnd.example+json': json('vendor'),
      'application/json': json('standard'),
      'multipart/form-data': json('form'),
    }),
    '/vendors': post({
      'application/vnd.first+json': json('first'),
      'application/vnd.second+json': json('second'),
    }),
    '/optional-vendors': post(
      {
        'application/vnd.first+json': json('first'),
        'application/vnd.second+json': json('second'),
      },
      false,
    ),
    '/single': post({ 'application/vnd.example+json': json('single') }),
    '/binary': {
      get: {
        responses: {
          200: {
            content: {
              'application/json': {
                schema: {
                  type: 'object',
                  required: ['inline', 'referenced'],
                  properties: {
                    inline: binary,
                    referenced: { $ref: '#/components/schemas/Binary' },
                  },
                },
              },
            },
          },
        },
      },
    },
    '/vendor-binary': {
      get: {
        responses: {
          200: {
            content: {
              'application/vnd.example+json': {
                schema: { $ref: '#/components/schemas/Binary' },
              },
            },
          },
        },
      },
    },
  },
  components: { schemas: { Binary: binary } },
}
