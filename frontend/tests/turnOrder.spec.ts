import { describe, expect, it } from 'vitest';

import type { IStep } from '../../libs/react-client/src/types';
import { nestMessages } from '../../libs/react-client/src/utils/message';

/**
 * A turn's order in the feed, live and after a cold resume.
 *
 * Live, the client gets every step: the user's message, the `on_message`
 * run under it, and the turn's lines under the run -- the artifact's card
 * among them -- plus tool steps. A cold resume replays the messages and the
 * run, not the tool steps: a line that hung under one is re-hung on the run
 * (`_transcript_of`). Both trees must read the same, top to bottom, or the
 * card that came first live comes second after a reload.
 */

const step = (
  id: string,
  type: string,
  parentId?: string,
  extra: Partial<IStep> = {}
): IStep =>
  ({
    id,
    parentId,
    name: type === 'run' ? 'on_message' : 'test',
    type,
    output: id,
    createdAt: '2026-12-23T00:00:00Z',
    ...extra
  }) as IStep;

// What the screen draws, in order: a step, then what hangs under it.
const read = (messages: IStep[]): string[] =>
  messages.flatMap((m) => [
    ...(m.type === 'run' ? [] : [m.id]),
    ...read(m.steps ?? [])
  ]);

describe('the order of a turn', () => {
  it('is the same live and after a cold resume', () => {
    const live = nestMessages([
      step('ask', 'user_message'),
      step('run', 'run', 'ask'),
      step('card', 'assistant_message', 'run', { artifact: 'A1' }),
      step('tool', 'tool', 'run'),
      step('in-tool', 'assistant_message', 'tool'),
      step('found', 'assistant_message', 'run'),
      step('later', 'assistant_message')
    ]);
    const resumed = nestMessages([
      step('ask', 'user_message'),
      step('run', 'run', 'ask'),
      step('card', 'assistant_message', 'run', { artifact: 'A1' }),
      step('in-tool', 'assistant_message', 'run'),
      step('found', 'assistant_message', 'run'),
      step('later', 'assistant_message')
    ]);

    const lines = (ids: string[]) => ids.filter((id) => id !== 'tool');
    expect(lines(read(live))).toEqual([
      'ask',
      'card',
      'in-tool',
      'found',
      'later'
    ]);
    expect(read(resumed)).toEqual(lines(read(live)));
  });

  it('put a card born at the root below the reply that announced it', () => {
    // The bug, kept as the reason for the rule: a card with no parent comes
    // after the whole turn, however early it was born.
    const live = nestMessages([
      step('ask', 'user_message'),
      step('run', 'run', 'ask'),
      step('card', 'assistant_message', undefined, { artifact: 'A1' }),
      step('found', 'assistant_message', 'run')
    ]);
    expect(read(live)).toEqual(['ask', 'found', 'card']);
  });
});
