import { describe, expect, it } from 'vitest';

import {
  EMPTY_ARTIFACTS,
  IArtifactFocusRequest,
  IArtifactsState
} from '../src/artifactsState';
import { resolveArtifactFocus } from '../src/useArtifacts';

/**
 * What a session's frames do to a tap made in another thread's tree.
 *
 * The request is answered once, by the first frame of a session: applied in
 * the thread it names when the node is there, dropped otherwise. A later
 * frame -- the tail of the session the tap was made in -- leaves it alone.
 * The wiring (the real frame handler, `clear()` on the way) is in
 * `frontend/tests/artifactFocus.spec.tsx`.
 */

const tree = (): IArtifactsState => ({
  ...EMPTY_ARTIFACTS,
  topics: [
    { id: 'T1', title: 'Смартфон', related: [] },
    { id: 'T2', title: 'Чехлы', related: [] }
  ],
  artifacts: [
    {
      id: 'A1',
      topic: 'T1',
      kind: 'search_photo',
      title: 'Смартфон',
      status: 'ready',
      summary: ''
    },
    {
      id: 'A2',
      topic: 'T2',
      kind: 'search_text',
      title: 'Чехлы',
      status: 'ready',
      summary: ''
    }
  ],
  active: { topic: 'T1' },
  rev: 4
});

const want = (topic: string, aid?: string): IArtifactFocusRequest => ({
  threadId: 't-2',
  topic,
  ...(aid ? { aid } : {})
});

describe('resolveArtifactFocus', () => {
  it('opens the artifact on the first frame of its thread', () => {
    expect(resolveArtifactFocus(want('T2', 'A2'), 't-2', true, tree())).toEqual(
      { keep: false, operation: { op: 'open', aid: 'A2' } }
    );
  });

  it('chooses the topic when no artifact was tapped', () => {
    expect(resolveArtifactFocus(want('T2'), 't-2', true, tree())).toEqual({
      keep: false,
      operation: { op: 'select', topic: 'T2' }
    });
  });

  it('waits through frames that are not a first one', () => {
    // The session the tap was made in is still talking until clear().
    expect(
      resolveArtifactFocus(want('T2', 'A2'), 't-2', false, tree())
    ).toEqual({ keep: true });
    expect(
      resolveArtifactFocus(want('T2', 'A2'), 't-1', false, tree())
    ).toEqual({ keep: true });
  });

  it('never fires in another thread, and is dropped there', () => {
    // A refused resume: the server opened a different thread. Kept, the
    // request would fire the next time t-2 is opened by hand.
    expect(resolveArtifactFocus(want('T2', 'A2'), 't-9', true, tree())).toEqual(
      { keep: false }
    );
    expect(resolveArtifactFocus(want('T2'), undefined, true, tree())).toEqual({
      keep: false
    });
  });

  it('is dropped without a word when the node is gone', () => {
    expect(resolveArtifactFocus(want('T2', 'A7'), 't-2', true, tree())).toEqual(
      { keep: false }
    );
    expect(resolveArtifactFocus(want('T5'), 't-2', true, tree())).toEqual({
      keep: false
    });
  });

  it('does not fall back to the topic when the artifact lives elsewhere', () => {
    // The record the tap was drawn from said A1 is in T2; the thread says
    // T1. The person asked for that artifact, not for "somewhere in T2".
    expect(resolveArtifactFocus(want('T2', 'A1'), 't-2', true, tree())).toEqual(
      { keep: false }
    );
  });
});
