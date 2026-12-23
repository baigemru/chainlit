import { describe, expect, it } from 'vitest';

import type { IStep } from '../../libs/react-client/src/types';
import { isAnswer, isScoredAnswer } from '../src/lib/answer';

const msg = (extra: Partial<IStep>): IStep =>
  ({
    id: 'm',
    name: 'bot',
    type: 'assistant_message',
    output: 'Нашёл 20 карточек.',
    createdAt: '2026-12-23T00:00:00Z',
    ...extra
  }) as IStep;

describe('the answer a turn is scored on', () => {
  it('is the last reply with words, not the button message under it', () => {
    const turn = [
      msg({ id: 'card', artifact: 'A1' }),
      msg({ id: 'found' }),
      msg({ id: 'button', output: '' })
    ];
    expect(turn.findLast(isScoredAnswer)?.id).toBe('found');
  });

  it('a button-only message is still an answer for the loader', () => {
    expect(isAnswer(msg({ output: '' }))).toBe(true);
    expect(isAnswer(msg({ artifact: 'A1' }))).toBe(false);
  });
});
