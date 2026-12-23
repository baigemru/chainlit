import type {
  IAccountAction,
  IAccountTone,
  IJsonSchema
} from '@chainlit/react-client';

/**
 * Flattens the JSON Schema `msgspec.json.schema` emits into the handful of
 * shapes a form can draw.
 *
 * Pure on purpose: every branch below is a claim about what msgspec 0.21.1
 * produces, and the only honest way to pin such a claim is to feed the
 * generator's real output to a function that touches nothing else.
 *
 * The one rule the rest of the form leans on: an unrecognised schema resolves
 * to `unsupported`, never to a throw. A field the client cannot draw still has
 * a stored value, and the page must keep submitting it unchanged rather than
 * refuse to open.
 */

export type FieldKind =
  | 'boolean'
  | 'enum'
  | 'number'
  | 'string'
  | 'multiselect'
  | 'tags'
  | 'markdown'
  | 'link'
  | 'cards'
  | 'quota'
  | 'element'
  | 'group'
  | 'hidden'
  | 'unsupported';

export type FieldWidget =
  | 'slider'
  | 'textarea'
  | 'password'
  | 'radio'
  | 'image'
  | 'title'
  | 'input'
  | 'badge';

export interface ResolvedField {
  name: string;
  /** Dot-notation address for react-hook-form, split. */
  path: string[];
  title: string;
  description?: string;
  kind: FieldKind;
  /** The schema after `$ref` and nullable-union resolution. */
  schema: IJsonSchema;
  readOnly: boolean;
  nullable: boolean;
  enumValues?: unknown[];
  enumLabels?: Record<string, string>;
  min?: number;
  max?: number;
  step?: number | 'any';
  format?: string;
  /** The widget that survived its preconditions — see `sliderUsable`. */
  widget?: FieldWidget;
  /** `group` only. */
  fields?: ResolvedField[];
  /**
   * `cards` only: the element's fields, addressed **relative to one element**.
   * The card prefixes `<field>.<index>` — the index is a rendering fact, not a
   * schema one, and baking it in here would make the resolution per-card.
   */
  itemFields?: ResolvedField[];
  /** `cards` only: the buttons `x-actions` put on every card. */
  actions?: IAccountAction[];
  /**
   * `cards` only: `x-actions-field`, the element field naming which of
   * `actions` a card offers. Undefined, every card offers all of them.
   */
  actionsField?: string;
  /** `badge` only: `x-tones`, the chip's tone per value. */
  tones?: Record<string, IAccountTone>;
}

export interface ResolvedTab {
  name: string;
  title: string;
  description?: string;
  fields: ResolvedField[];
  /** The buttons `x-actions` put in the tab header. */
  actions?: IAccountAction[];
  /** `x-icon`: a lucide name for the menu row, the vocabulary `cl.Action` uses. */
  icon?: string;
  /**
   * `x-pinned`: the application asked for a row of its own in the left
   * sidebar, beside the chat history. Undefined rather than `false` for the
   * sections that did not: the flag is a request, and a schema that never
   * made one should read the same as one written before the key existed.
   */
  pinned?: boolean;
  /**
   * `x-badge`: the account badge (`@cl.on_account_badge`) counts this
   * section's unseen entries, so its pinned row carries the number too.
   */
  badge?: boolean;
  /**
   * `x-group`: the caption the menu draws over this section and the ones
   * after it that name the same group. The engine refuses a section without
   * one at registration (`chainlit.account.register`), so every section has
   * it; the sections stay in declaration order.
   */
  group?: string;
  /**
   * `x-layout` of the group's page, read off the group's first section:
   * `stack` (every section a card on one page), `list` (sections listed on
   * the left, one open on the right) or `pages` (each section a page of its
   * own, reached from the sidebar). Absent is `stack`.
   */
  layout?: AccountLayoutKind;
  /**
   * `x-place: "panel"` on the group's first section: the group's page is
   * work, not account -- the left panel shows it as a row (under the pinned
   * sections) and the avatar menu does not.
   */
  place?: 'panel';
  /**
   * `x-soon`: the section is announced, not served. It keeps its place in the
   * sidebar and in its group's list with a "soon" chip, and opens nothing.
   */
  soon?: boolean;
  /** `x-columns`: the section's fields in a grid this many columns wide. */
  columns?: number;
}

export type AccountLayoutKind = 'stack' | 'list' | 'pages';

export interface ResolvedForm {
  /**
   * Every section, in declaration order. A top-level field that is not a
   * section is a hidden leaf -- the engine refuses any other -- and is not
   * drawn: its value rides in the form's values like any hidden leaf's.
   */
  tabs: ResolvedTab[];
  /**
   * The top-level field marked `x-panel`, if any: the user's layout of the
   * pinned sections lives there (`/project/account/panel`).
   */
  panel?: string;
}

/** One section's matches, as `searchFields` groups them. */
export interface SearchGroup {
  section: { name: string; title: string };
  fields: ResolvedField[];
}

const DEF_PREFIX = '#/$defs/';

/** A `$ref` chain deeper than this is a schema we do not understand. */
const MAX_DEPTH = 8;

interface Resolution {
  schema: IJsonSchema;
  nullable: boolean;
  unsupported: boolean;
}

const isSchema = (value: unknown): value is IJsonSchema =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/**
 * `$ref` → the definition, with the property's own keys layered back over it.
 *
 * The layering is load-bearing in both directions msgspec uses: for an `Enum`
 * class the `enum` lives in the def while `title` and `default` stay on the
 * property, and for a nullable field the `format` lives inside the `anyOf`
 * while `title` and `x-widget` stay outside it. Unwrapping without re-layering
 * silently drops whichever half the author actually wrote.
 */
const resolveSchema = (
  node: IJsonSchema,
  defs: Record<string, IJsonSchema>,
  depth = 0
): Resolution => {
  if (depth > MAX_DEPTH) {
    return { schema: node, nullable: false, unsupported: true };
  }

  if (typeof node.$ref === 'string') {
    const { $ref, ...own } = node;
    const def = $ref.startsWith(DEF_PREFIX)
      ? defs[$ref.slice(DEF_PREFIX.length)]
      : undefined;
    if (!isSchema(def)) {
      return { schema: own, nullable: false, unsupported: true };
    }
    const inner = resolveSchema(def, defs, depth + 1);
    return { ...inner, schema: { ...inner.schema, ...own } };
  }

  if (Array.isArray(node.anyOf)) {
    const { anyOf, ...own } = node;
    const branches = anyOf.filter(isSchema);
    const nulls = branches.filter((branch) => branch.type === 'null');
    const rest = branches.filter((branch) => branch.type !== 'null');
    // `X | None` and nothing else. A real union has no single control.
    if (nulls.length === 1 && rest.length === 1) {
      const inner = resolveSchema(rest[0], defs, depth + 1);
      return {
        schema: { ...inner.schema, ...own },
        nullable: true,
        unsupported: inner.unsupported
      };
    }
    return { schema: own, nullable: false, unsupported: true };
  }

  if (node.oneOf || node.allOf || Array.isArray(node.type)) {
    return { schema: node, nullable: false, unsupported: true };
  }

  return { schema: node, nullable: false, unsupported: false };
};

const widgetOf = (schema: IJsonSchema): string | undefined => {
  const widget = schema['x-widget'];
  return typeof widget === 'string' ? widget : undefined;
};

const labelsOf = (schema: IJsonSchema): Record<string, string> | undefined => {
  const labels = schema['x-enum-labels'];
  return isSchema(labels) ? (labels as Record<string, string>) : undefined;
};

/**
 * The `enum` in the order the application declared, not the one msgspec
 * emitted.
 *
 * `msgspec.json.schema` sorts an Enum's members, which drops "not chosen"
 * between two province names and leaves the author no way to say otherwise.
 * `x-enum-labels` is an object, and an object's keys keep insertion order, so
 * the application has already written the order down — this reads it back.
 *
 * A stable sort rather than a rebuild: a value the labels do not name is still
 * an option, keeps the schema's order among its kind and lands after the named
 * ones. Nothing is dropped and nothing is duplicated, which a lookup keyed on
 * `String(value)` could not promise for an enum mixing `1` and `"1"`.
 */
const orderEnum = (
  values: unknown[],
  labels: Record<string, string> | undefined
): unknown[] => {
  if (!labels) return values;
  const declared = new Map<string, number>();
  Object.keys(labels).forEach((key, index) => declared.set(key, index));
  const rank = (value: unknown) =>
    declared.get(String(value)) ?? Number.MAX_SAFE_INTEGER;
  return [...values].sort((a, b) => rank(a) - rank(b));
};

/**
 * `x-actions`, entry by entry.
 *
 * An entry missing `name` or `label` is dropped rather than drawn: a button
 * with no name posts to no route, and one with no label is a blank rectangle
 * the user is invited to press.
 */
export const actionsOf = (
  schema: IJsonSchema
): IAccountAction[] | undefined => {
  const raw: unknown = schema['x-actions'];
  if (!Array.isArray(raw)) return undefined;
  const actions = (raw as unknown[]).filter(
    (entry): entry is IAccountAction =>
      isSchema(entry) &&
      typeof entry.name === 'string' &&
      typeof entry.label === 'string'
  );
  return actions.length > 0 ? actions : undefined;
};

const TONES: readonly IAccountTone[] = [
  'success',
  'warning',
  'danger',
  'muted'
];

/**
 * `x-tones`, keeping only the tones the chip knows. A value with a tone the
 * client has no colour for falls to `muted` with every unlisted value, rather
 * than drawing a chip with no colour at all.
 */
const tonesOf = (
  schema: IJsonSchema
): Record<string, IAccountTone> | undefined => {
  const raw: unknown = schema['x-tones'];
  if (!isSchema(raw)) return undefined;
  return Object.fromEntries(
    Object.entries(raw).filter(([, tone]) =>
      TONES.includes(tone as IAccountTone)
    )
  ) as Record<string, IAccountTone>;
};

const textOf = (schema: IJsonSchema, key: string): string | undefined => {
  const value = schema[key];
  return typeof value === 'string' && value ? value : undefined;
};

/**
 * `x-pinned`, and only the boolean `true`.
 *
 * A pinned row costs the sidebar vertical space the thread list wants, so the
 * flag is read strictly: the string `"true"` a hand-written schema might carry
 * is not a request, and treating it as one would put a section on screen that
 * nobody asked to put there.
 */
const pinnedOf = (schema: IJsonSchema): boolean | undefined =>
  schema['x-pinned'] === true ? true : undefined;

const layoutOf = (schema: IJsonSchema): AccountLayoutKind | undefined => {
  const value = schema['x-layout'];
  return value === 'stack' || value === 'list' || value === 'pages'
    ? value
    : undefined;
};

/** `x-columns`, a small whole number; anything else is one column. */
export const columnsOf = (schema: IJsonSchema): number | undefined => {
  const value = schema['x-columns'];
  return typeof value === 'number' && Number.isInteger(value) && value > 1
    ? Math.min(value, 4)
    : undefined;
};

const stepOf = (schema: IJsonSchema): number | 'any' => {
  if (typeof schema.multipleOf === 'number') return schema.multipleOf;
  return schema.type === 'integer' ? 1 : 'any';
};

const isObjectSchema = (resolution: Resolution): boolean =>
  !resolution.unsupported &&
  resolution.schema.type === 'object' &&
  isSchema(resolution.schema.properties);

const buildField = (
  name: string,
  node: IJsonSchema,
  parentPath: string[],
  defs: Record<string, IJsonSchema>,
  allowGroup: boolean
): ResolvedField => {
  const resolution = resolveSchema(node, defs);
  const schema = resolution.schema;
  const path = [...parentPath, name];

  const base = {
    name,
    path,
    title: typeof schema.title === 'string' ? schema.title : name,
    description:
      typeof schema.description === 'string' ? schema.description : undefined,
    schema,
    readOnly: schema.readOnly === true,
    nullable: resolution.nullable
  };

  const unsupported = (): ResolvedField => ({
    ...base,
    kind: 'unsupported'
  });

  const widget = widgetOf(schema);

  // First, ahead of the refusal too: a hidden leaf is the application's own
  // bookkeeping -- the id a card is about, whether an entry was seen -- and
  // its value is carried back by the form whatever its type. Resolving it
  // any further would only decide how to draw something that is not drawn,
  // and an unrecognised type would be drawn anyway, as read-only JSON.
  if (widget === 'hidden') {
    return { ...base, kind: 'hidden' };
  }

  if (resolution.unsupported) return unsupported();

  if (widget === 'markdown') {
    return { ...base, kind: 'markdown' };
  }

  // A runtime element of the application (`public/elements/<x-element>.jsx`)
  // in place of the field: a control the schema has no word for -- a top-up
  // with its own arithmetic and route -- drawn by the app, which fetches and
  // posts on its own. The field's value goes in as `props.value`; nothing
  // here is edited by the form.
  if (widget === 'element') {
    return typeof schema['x-element'] === 'string' && schema['x-element']
      ? { ...base, kind: 'element' }
      : unsupported();
  }

  // Before the generic string rule: a link is a string whose value is an
  // address, and a disabled text box showing "/billing/portal" is not a way
  // into the billing portal.
  if (widget === 'link') {
    return { ...base, kind: 'link' };
  }

  if (schema.type === 'boolean') {
    return { ...base, kind: 'boolean' };
  }

  if (Array.isArray(schema.enum)) {
    const enumLabels = labelsOf(schema);
    return {
      ...base,
      kind: 'enum',
      enumValues: orderEnum(schema.enum, enumLabels),
      enumLabels,
      // `badge` means something only inside a card, like `image` and
      // `title`; outside one Field draws the select an enum always was.
      widget: widget === 'radio' || widget === 'badge' ? widget : undefined,
      tones: widget === 'badge' ? tonesOf(schema) : undefined
    };
  }

  if (schema.type === 'integer' || schema.type === 'number') {
    const min = typeof schema.minimum === 'number' ? schema.minimum : undefined;
    const max = typeof schema.maximum === 'number' ? schema.maximum : undefined;
    // A range input with no range is a slider from 0 to 100 over a field that
    // means neither; fall back to the number box rather than invent bounds.
    const sliderUsable =
      widget === 'slider' && min !== undefined && max !== undefined;
    return {
      ...base,
      kind: 'number',
      min,
      max,
      step: stepOf(schema),
      widget: sliderUsable ? 'slider' : undefined
    };
  }

  if (schema.type === 'string') {
    return {
      ...base,
      kind: 'string',
      format: typeof schema.format === 'string' ? schema.format : undefined,
      // `image`, `title` and `input` mean something only inside a card;
      // outside one the card component never sees them and Field falls back
      // to a text box, which is what a string field is.
      widget:
        widget === 'textarea' ||
        widget === 'password' ||
        widget === 'image' ||
        widget === 'title' ||
        widget === 'input' ||
        widget === 'badge'
          ? widget
          : undefined,
      // A status kept as a plain string still wants its words and colour:
      // the labels are read here too, not only on an `enum`.
      enumLabels: widget === 'badge' ? labelsOf(schema) : undefined,
      tones: widget === 'badge' ? tonesOf(schema) : undefined
    };
  }

  if (schema.type === 'array') {
    if (!isSchema(schema.items)) return unsupported();
    const items = resolveSchema(schema.items, defs);
    if (items.unsupported) return unsupported();
    // An array of objects is a list of cards only when the application asked
    // for cards. Without the widget there is no layout for it, and guessing
    // one would draw a Struct the author meant to keep off the page.
    if (widget === 'cards' && isObjectSchema(items)) {
      return {
        ...base,
        kind: 'cards',
        itemFields: buildFields(items.schema, [], defs, false),
        actions: actionsOf(schema),
        actionsField:
          typeof schema['x-actions-field'] === 'string'
            ? schema['x-actions-field']
            : undefined
      };
    }
    // Quota bars read fixed keys of the element (`label`, `left`, `total`,
    // `text`, `note`, `badge`), so the element's own schema is not resolved
    // into fields: there is nothing in it to edit and nothing to search.
    if (widget === 'quota' && isObjectSchema(items)) {
      return { ...base, kind: 'quota' };
    }
    if (Array.isArray(items.schema.enum)) {
      // The labels may sit on the item schema or beside the array; either
      // way they are the declaration order the checkbox list is drawn in.
      const enumLabels = labelsOf(items.schema) ?? labelsOf(schema);
      return {
        ...base,
        kind: 'multiselect',
        enumValues: orderEnum(items.schema.enum, enumLabels),
        enumLabels
      };
    }
    if (items.schema.type === 'string') {
      return { ...base, kind: 'tags' };
    }
    return unsupported();
  }

  if (isObjectSchema(resolution)) {
    // One level of nesting inside a tab is a fieldset; two is a schema this
    // form has no layout for, and drawing it wrong is worse than saying so.
    if (!allowGroup) return unsupported();
    return {
      ...base,
      kind: 'group',
      fields: buildFields(schema, path, defs, false)
    };
  }

  return unsupported();
};

const buildFields = (
  object: IJsonSchema,
  parentPath: string[],
  defs: Record<string, IJsonSchema>,
  allowGroup: boolean
): ResolvedField[] => {
  const properties = isSchema(object.properties) ? object.properties : {};
  return Object.entries(properties)
    .filter(([, node]) => isSchema(node))
    .map(([name, node]) =>
      buildField(name, node as IJsonSchema, parentPath, defs, allowGroup)
    );
};

export const resolveForm = (schema: IJsonSchema): ResolvedForm => {
  const defs = isSchema(schema.$defs)
    ? (schema.$defs as Record<string, IJsonSchema>)
    : {};
  const root = resolveSchema(schema, defs).schema;
  const properties = isSchema(root.properties) ? root.properties : {};

  const tabs: ResolvedTab[] = [];
  let panel: string | undefined;

  // Declaration order is the application's layout: msgspec keeps Struct field
  // order in `properties`, and nothing here may reorder it.
  for (const [name, node] of Object.entries(properties)) {
    if (!isSchema(node)) continue;
    if (node['x-panel'] === true) panel = name;
    const resolution = resolveSchema(node, defs);
    // A hidden Struct is not a section: a menu row that opens onto nothing
    // is worse than no row. Its value rides in the form's values regardless.
    if (
      isObjectSchema(resolution) &&
      widgetOf(resolution.schema) !== 'hidden'
    ) {
      tabs.push({
        name,
        title:
          typeof resolution.schema.title === 'string'
            ? resolution.schema.title
            : name,
        description:
          typeof resolution.schema.description === 'string'
            ? resolution.schema.description
            : undefined,
        fields: buildFields(resolution.schema, [name], defs, true),
        // The property's keys are layered over the `$ref`ed def, so an
        // `x-actions` written beside the `$ref` is visible here.
        actions: actionsOf(resolution.schema),
        icon: textOf(resolution.schema, 'x-icon'),
        pinned: pinnedOf(resolution.schema),
        badge: resolution.schema['x-badge'] === true ? true : undefined,
        group: textOf(resolution.schema, 'x-group'),
        layout: layoutOf(resolution.schema),
        place: resolution.schema['x-place'] === 'panel' ? 'panel' : undefined,
        soon: resolution.schema['x-soon'] === true ? true : undefined,
        columns: columnsOf(resolution.schema)
      });
    }
  }

  return { tabs, panel };
};

/**
 * A group matches when its own text does or any field under it does.
 *
 * Why the whole group and not the child: a fieldset is one value the
 * application grouped on purpose, and half of it on screen — the half whose
 * caption happened to carry the query — reads as a different form.
 */
const matches = (field: ResolvedField, needle: string): boolean =>
  field.kind !== 'hidden' &&
  (field.title.toLowerCase().includes(needle) ||
    (field.description ?? '').toLowerCase().includes(needle) ||
    (field.fields ?? []).some((child) => matches(child, needle)));

/**
 * The fields of every section whose caption or helper text carries `query`.
 *
 * Pure, and deliberately not a component: what the search finds is a claim
 * worth testing without a DOM. Declaration order is kept throughout — the
 * application's layout is the only ordering this form has — and a card's
 * element fields are not searched: they are values of one field, not fields
 * of the page, and matching one would have to draw a card out of its list.
 */
export const searchFields = (
  form: ResolvedForm,
  query: string
): SearchGroup[] => {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];

  const groups: SearchGroup[] = [];
  const take = (
    section: { name: string; title: string },
    fields: ResolvedField[]
  ) => {
    const found = fields.filter((field) => matches(field, needle));
    if (found.length > 0) groups.push({ section, fields: found });
  };

  for (const tab of form.tabs) {
    take({ name: tab.name, title: tab.title }, tab.fields);
  }
  return groups;
};

/**
 * Whether a card draws `child` as a control: a switch, the one thing a card
 * lets the user change. `Cards` draws by it and `hasEditable` counts by it,
 * so a card that grows a second control changes both or neither.
 */
export const isCardControl = (child: ResolvedField): boolean =>
  !child.readOnly &&
  (child.kind === 'boolean' ||
    (child.kind === 'string' && child.widget === 'input'));

/** The fields of the section `name`. An unknown name has no fields. */
export const sectionFields = (
  form: ResolvedForm,
  name: string | null | undefined
): ResolvedField[] => form.tabs.find((tab) => tab.name === name)?.fields ?? [];

/**
 * The section on screen for an address that asked for `wanted`: that one if
 * the form has it, else the first -- `?tab=` may name a section the
 * application has since renamed or dropped, and the dialog opens on
 * something rather than on nothing. `undefined` only for a form with no
 * sections at all.
 *
 * One rule for the two readers that must agree on it: the layout, which
 * draws the section, and the dialog, which tells the server which one is
 * open. With two, the application heard a stale name, or none, for the
 * section the user was looking at.
 */
export const visibleSection = (
  form: ResolvedForm,
  wanted: string | null | undefined
): string | undefined => {
  const names = form.tabs.map((tab) => tab.name);
  return names.find((name) => name === wanted) ?? names[0];
};

/**
 * Whether the user can change anything among `fields`.
 *
 * Asked of the section on screen, so the dialog can say "nothing to save
 * here" instead of offering a Save that has nothing to commit -- a feed of
 * read-outs under a Save button reads as a promise that something on it can
 * be edited. Decided from the schema, not from the values: a card list with
 * no cards today is still a list whose switches would be editable, and a
 * bar that came and went with the data would move under the user's thumb.
 *
 * A card list counts only for its switches, the one control a card carries
 * (see `Cards`); markdown, links and quota bars are displays; `unsupported` is shown as
 * JSON and sent back as it came; `hidden` is never shown at all.
 */
export const hasEditable = (fields: ResolvedField[]): boolean =>
  fields.some((field) => {
    if (field.readOnly) return false;
    switch (field.kind) {
      case 'group':
        return hasEditable(field.fields ?? []);
      case 'cards':
        return (field.itemFields ?? []).some(isCardControl);
      case 'markdown':
      case 'link':
      case 'quota':
      case 'element':
      case 'hidden':
      case 'unsupported':
        return false;
      default:
        return true;
    }
  });
