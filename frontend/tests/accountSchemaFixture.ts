import type { IJsonSchema } from '@chainlit/react-client';

/**
 * A schema whose only section, `general`, holds `properties` -- the shape
 * `msgspec.json.schema` emits for
 *
 *     class General(msgspec.Struct): ...   # the properties
 *     class Root(msgspec.Struct):
 *         general: Annotated[General, Meta(title="Общие",
 *             extra_json_schema={"x-group": "Аккаунт"})] = ...
 *
 * The engine accepts no other top level: every visible field sits in a
 * section, and every section names its group. Specs about one field's
 * resolution wrap it here rather than each spell the two `$defs` out.
 */
export const oneSection = (
  properties: Record<string, IJsonSchema>,
  defs: Record<string, IJsonSchema> = {}
): IJsonSchema => ({
  $ref: '#/$defs/Root',
  $defs: {
    Root: {
      title: 'Root',
      type: 'object',
      properties: {
        general: {
          title: 'Общие',
          'x-group': 'Аккаунт',
          $ref: '#/$defs/General'
        }
      },
      required: []
    },
    General: { title: 'General', type: 'object', properties, required: [] },
    ...defs
  }
});
