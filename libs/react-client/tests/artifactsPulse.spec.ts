import { describe, expect, it } from 'vitest';

import {
  EMPTY_ARTIFACTS,
  IArtifactAddress,
  IArtifactsPulse,
  IArtifactsState
} from '../src/artifactsState';
import { noteArtifactsPulse } from '../src/useArtifacts';

/**
 * When the address chip flashes.
 *
 * The flash says "what you are writing about just changed". It must not fire
 * on a page load (the handshake restates the address), on a reconnect (the
 * same address again) or on a frame that only fills in a card; it must fire
 * on every real change, whoever made it.
 */

const at = (active: IArtifactAddress | null, rev = 0): IArtifactsState => ({
  ...EMPTY_ARTIFACTS,
  topics: [
    { id: 'T1', title: 'Смартфон', related: [] },
    { id: 'T2', title: 'Чехлы', related: [] }
  ],
  active,
  rev
});

const seen = (pulse: number, session = 's1'): IArtifactsPulse => ({
  session,
  pulse
});

describe('noteArtifactsPulse', () => {
  it('takes the first frame of a session as a baseline', () => {
    // A reload: the atom is empty, the frame names T2. Not news.
    const next = noteArtifactsPulse(
      { session: undefined, pulse: 0 },
      EMPTY_ARTIFACTS,
      at({ topic: 'T2' }),
      's1'
    );
    expect(next).toEqual(seen(0));
  });

  it('flashes when the active address changes', () => {
    const next = noteArtifactsPulse(
      seen(3),
      at({ topic: 'T1' }),
      at({ topic: 'T2', aid: 'A2' }),
      's1'
    );
    expect(next).toEqual(seen(4));
  });

  it('flashes when an artifact is chosen inside the same topic', () => {
    expect(
      noteArtifactsPulse(
        seen(0),
        at({ topic: 'T1' }),
        at({ topic: 'T1', aid: 'A1' }),
        's1'
      ).pulse
    ).toBe(1);
  });

  it('flashes on clear too: the chip now says something else', () => {
    expect(
      noteArtifactsPulse(seen(0), at({ topic: 'T1' }), at(null), 's1').pulse
    ).toBe(1);
  });

  it('stays quiet when the address is restated', () => {
    // A reconnect replay, or a frame that only moved a card's progress.
    const pulse = seen(2);
    expect(
      noteArtifactsPulse(
        pulse,
        at({ topic: 'T2', aid: 'A2' }, 1),
        at({ topic: 'T2', aid: 'A2' }, 2),
        's1'
      )
    ).toBe(pulse);
  });

  it('resets the baseline in a new session but keeps the counter', () => {
    // A new chat or a handoff: the successor's first frame is not news, and
    // the next flash must get a key the chip has not used.
    const next = noteArtifactsPulse(
      seen(5, 's1'),
      at({ topic: 'T1' }),
      at({ topic: 'T2' }),
      's2'
    );
    expect(next).toEqual(seen(5, 's2'));
  });
});
