import { describe, expect, it } from 'vitest';

import type { ElementSidebarHistory } from '../src/state';
import type { IElementSidebarState } from '../src/types';
import { noteVisited } from '../src/useElementSidebar';

/** The trail behind the panel's back button: tabs that were on screen. */

const ALL = ['a', 'b', 'c', 'd', 'e'];

const panel = (
  active: string | null,
  { ids = ALL, visible = true }: { ids?: string[]; visible?: boolean } = {}
): IElementSidebarState => ({
  slots: ids.map((id) => ({
    id,
    title: id,
    elements: [],
    closable: true,
    canvas: false
  })),
  active,
  visible,
  rev: 1
});

const NONE: ElementSidebarHistory = {
  session: undefined,
  current: undefined,
  back: []
};

const replay = (...frames: IElementSidebarState[]) =>
  frames.reduce((seen, frame) => noteVisited(seen, frame, 's1'), NONE);

describe('visited tabs', () => {
  it('starts with nowhere to go back to', () => {
    expect(replay(panel('a')).back).toEqual([]);
  });

  it('keeps the last three, oldest first', () => {
    const seen = replay(...ALL.map((id) => panel(id)));

    expect(seen.back).toEqual(['b', 'c', 'd']);
  });

  it('records a return to an earlier tab as a visit', () => {
    expect(replay(panel('a'), panel('b'), panel('a')).back).toEqual(['a', 'b']);
  });

  it('ignores a switch nobody saw', () => {
    const seen = replay(
      panel('a'),
      panel('b', { visible: false }),
      panel('c', { visible: false }),
      panel('c')
    );

    expect(seen.back).toEqual(['a']);
  });

  it('drops a closed tab and never offers the tab on screen', () => {
    const seen = replay(
      panel('a'),
      panel('b'),
      // Closed; the panel falls back on the neighbour.
      panel('a', { ids: ['a', 'c'] })
    );

    expect(seen.back).toEqual([]);
  });

  it('folds the repeats a closed tab leaves behind', () => {
    const seen = replay(
      panel('a'),
      panel('b'),
      panel('a'),
      panel('c'),
      panel('c', { ids: ['a', 'c'] })
    );

    expect(seen.back).toEqual(['a']);
  });

  it('starts over in another session', () => {
    const seen = replay(panel('a'), panel('b'));

    expect(noteVisited(seen, panel('c'), 's2').back).toEqual([]);
  });

  it('is the same object when nothing moved', () => {
    const seen = replay(panel('a'), panel('b'));

    expect(noteVisited(seen, panel('b'), 's1')).toBe(seen);
  });
});
