import { describe, expect, it } from 'vitest';

import {
  EMPTY_ARTIFACTS,
  IArtifactNode,
  IArtifactsState,
  artifactsFromFrame,
  parseArtifactsMeta
} from '../src/artifactsState';
import { applyArtifactsOp, buildArtifactTree } from '../src/useArtifacts';
import { messageAddress } from '../src/useChatInteract';

/**
 * The client's whole opinion about the thread's address and tree.
 *
 * As with the panel, there is no copy of the server's model here: a full
 * `artifacts.state` overwrites whatever these produced. What they must get
 * right is the frame between a tap and that answer, the tree three places
 * draw, the record another thread's metadata holds, and -- most of all --
 * which address a message goes out with.
 */

const node = (
  id: string,
  topic: string,
  over: Partial<IArtifactNode> = {}
): IArtifactNode => ({
  id,
  topic,
  kind: 'search_photo',
  title: id,
  status: 'ready',
  summary: '',
  ...over
});

const twoTopics = (over: Partial<IArtifactsState> = {}): IArtifactsState => ({
  topics: [
    { id: 'T1', title: 'Смартфон', related: [] },
    { id: 'T2', title: 'Чехлы', related: ['T1'] }
  ],
  artifacts: [
    node('A1', 'T1', { slot: 'art-A1' }),
    node('A2', 'T2'),
    node('A1.1', 'T1', { parent: 'A1', kind: 'shortlist' })
  ],
  active: { topic: 'T2', aid: 'A2' },
  limits: null,
  rev: 7,
  ...over
});

describe('applyArtifactsOp', () => {
  it('selects a topic alone, without an artifact', () => {
    const next = applyArtifactsOp(twoTopics(), { op: 'select', topic: 'T1' });
    expect(next.active).toStrictEqual({ topic: 'T1' });
  });

  it('selects an artifact inside its topic', () => {
    const next = applyArtifactsOp(twoTopics(), {
      op: 'select',
      topic: 'T1',
      aid: 'A1.1'
    });
    expect(next.active).toEqual({ topic: 'T1', aid: 'A1.1' });
  });

  it('never moves rev: the next artifacts.user quotes the server count', () => {
    const next = applyArtifactsOp(twoTopics(), { op: 'select', topic: 'T1' });
    expect(next.rev).toBe(7);
    expect(applyArtifactsOp(next, { op: 'open', aid: 'A2' }).rev).toBe(7);
  });

  it('refuses what the tree cannot back', () => {
    const state = twoTopics();
    // An unknown topic, an unknown artifact, an artifact of another topic:
    // nothing to address, and the server will redraw anyway.
    expect(applyArtifactsOp(state, { op: 'select', topic: 'T9' })).toBe(state);
    expect(
      applyArtifactsOp(state, { op: 'select', topic: 'T1', aid: 'A9' })
    ).toBe(state);
    expect(
      applyArtifactsOp(state, { op: 'select', topic: 'T1', aid: 'A2' })
    ).toBe(state);
    expect(applyArtifactsOp(state, { op: 'open', aid: 'A9' })).toBe(state);
  });

  it('open takes the topic from the node', () => {
    const next = applyArtifactsOp(twoTopics(), { op: 'open', aid: 'A1' });
    expect(next.active).toEqual({ topic: 'T1', aid: 'A1' });
  });

  it('returns the state itself when the address does not move', () => {
    const state = twoTopics();
    expect(
      applyArtifactsOp(state, { op: 'select', topic: 'T2', aid: 'A2' })
    ).toBe(state);
  });
});

describe('buildArtifactTree', () => {
  it('nests children under their root, topics and roots in array order', () => {
    const tree = buildArtifactTree(twoTopics());
    expect(tree.map((t) => t.topic.id)).toEqual(['T1', 'T2']);
    expect(tree[0].roots.map((r) => r.node.id)).toEqual(['A1']);
    expect(tree[0].roots[0].children.map((c) => c.node.id)).toEqual(['A1.1']);
    expect(tree[1].roots.map((r) => r.node.id)).toEqual(['A2']);
  });

  it('keeps a topic with nothing in it yet', () => {
    const tree = buildArtifactTree({
      topics: [{ id: 'T1', title: 'Смартфон', related: [] }],
      artifacts: []
    });
    expect(tree).toEqual([
      { topic: { id: 'T1', title: 'Смартфон', related: [] }, roots: [] }
    ]);
  });

  it('draws an orphan as a root rather than losing it', () => {
    const tree = buildArtifactTree({
      topics: [
        { id: 'T1', title: 'a', related: [] },
        { id: 'T2', title: 'b', related: [] }
      ],
      artifacts: [
        node('A1', 'T1'),
        node('A1.1', 'T1', { parent: 'A0' }),
        node('A2.1', 'T2', { parent: 'A1' })
      ]
    });
    expect(tree[0].roots.map((r) => r.node.id)).toEqual(['A1', 'A1.1']);
    expect(tree[0].roots[0].children).toEqual([]);
    expect(tree[1].roots.map((r) => r.node.id)).toEqual(['A2.1']);
  });

  it('ends on a parent cycle', () => {
    const tree = buildArtifactTree({
      topics: [{ id: 'T1', title: 'a', related: [] }],
      artifacts: [
        node('A1', 'T1'),
        node('X', 'T1', { parent: 'Y' }),
        node('Y', 'T1', { parent: 'X' })
      ]
    });
    expect(tree[0].roots.map((r) => r.node.id)).toEqual(['A1']);
  });
});

describe('parseArtifactsMeta', () => {
  it('reads a record into the client view, defaults filled in', () => {
    // The record is the frame less `rev`, as msgspec writes it: camelCase,
    // defaults omitted, explicit nulls on optional ids.
    const state = parseArtifactsMeta({
      topics: [{ id: 'T1', title: 'Смартфон' }],
      artifacts: [
        {
          id: 'A1',
          topic: 'T1',
          kind: 'search_photo',
          title: 'Смартфон',
          parent: null,
          badge: '20',
          cardStep: 'step-1',
          card: {
            kindLabel: 'Поиск по фото',
            facts: [{ label: 'карточек', value: '20' }],
            thumbs: [{ url: '/public/thumbs/phone-1.svg', price: '¥410' }],
            more: 16,
            actions: [{ id: 'act-1', name: 'analyze', payload: { aid: 'A1' } }]
          }
        }
      ],
      active: { topic: 'T1', aid: null },
      limits: { searches: { used: 1, max: 6 } }
    });
    expect(state.topics).toEqual([
      { id: 'T1', title: 'Смартфон', related: [] }
    ]);
    expect(state.artifacts[0]).toEqual({
      id: 'A1',
      topic: 'T1',
      kind: 'search_photo',
      title: 'Смартфон',
      status: 'running',
      summary: '',
      badge: '20',
      cardStep: 'step-1',
      card: {
        kindLabel: 'Поиск по фото',
        progressText: '',
        facts: [{ label: 'карточек', value: '20' }],
        thumbs: [
          { url: '/public/thumbs/phone-1.svg', price: '¥410', label: '' }
        ],
        more: 16,
        actions: [{ id: 'act-1', name: 'analyze', payload: { aid: 'A1' } }]
      }
    });
    expect(state.active).toEqual({ topic: 'T1' });
    expect(state.limits).toEqual({
      topics: { used: 0 },
      searches: { used: 1, max: 6 },
      artifacts: { used: 0 }
    });
    expect(state.rev).toBe(0);
  });

  it('is the empty state for anything that is not a record', () => {
    for (const meta of [undefined, null, 'x', 3, []]) {
      expect(parseArtifactsMeta(meta)).toEqual(EMPTY_ARTIFACTS);
    }
  });

  it('drops an entry that is not the shape and keeps the rest', () => {
    const state = parseArtifactsMeta({
      topics: [{ id: 'T1', title: 'a' }, { id: 5 }, 'T2'],
      artifacts: [node('A1', 'T1'), { id: 'A2', topic: 'T1' }],
      active: 'T1'
    });
    expect(state.topics.map((t) => t.id)).toEqual(['T1']);
    expect(state.artifacts.map((n) => n.id)).toEqual(['A1']);
    expect(state.active).toBeNull();
  });

  it('keeps when an artifact was made -- the topic tab shows it', () => {
    const state = parseArtifactsMeta({
      topics: [{ id: 'T1', title: 'a' }],
      artifacts: [
        { ...node('A1', 'T1'), created: '2026-12-23T10:00:00Z' },
        node('A2', 'T1')
      ]
    });
    expect(state.artifacts.map((n) => n.created)).toEqual([
      '2026-12-23T10:00:00Z',
      undefined
    ]);
  });

  it('a frame is the same conversion plus its rev', () => {
    const frame = {
      topics: [{ id: 'T1', title: 'a' }],
      artifacts: [],
      active: { topic: 'T1' },
      limits: null,
      rev: 4
    };
    expect(artifactsFromFrame(frame)).toEqual({
      ...parseArtifactsMeta(frame),
      rev: 4
    });
    expect(artifactsFromFrame({}).rev).toBe(0);
  });
});

describe('messageAddress', () => {
  it('sends the thread address when the caller says nothing', () => {
    expect(messageAddress({}, { topic: 'T2', aid: 'A2' })).toEqual({
      topic: 'T2',
      aid: 'A2'
    });
  });

  it('sends nothing when the thread has no address', () => {
    expect(messageAddress({}, null)).toBeUndefined();
  });

  it('lets an explicit address win over the thread’s, null included', () => {
    expect(
      messageAddress({ address: { topic: 'T1', aid: 'A1' } }, { topic: 'T2' })
    ).toEqual({ topic: 'T1', aid: 'A1' });
    expect(messageAddress({ address: null }, { topic: 'T2' })).toBeUndefined();
  });

  it('takes an explicit undefined as "left out", not as "no address"', () => {
    // `{ address: props.address }` from an element with no address of its
    // own must still carry the thread's address.
    expect(messageAddress({ address: undefined }, { topic: 'T2' })).toEqual({
      topic: 'T2'
    });
  });

  it('spells a topic-only address without an aid key', () => {
    expect(messageAddress({}, { topic: 'T1' })).toStrictEqual({ topic: 'T1' });
  });
});
