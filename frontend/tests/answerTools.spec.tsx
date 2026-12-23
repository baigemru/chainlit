import { render, screen } from '@testing-library/react';
import { MessageContext, defaultMessageContext } from 'contexts/MessageContext';
import { describe, expect, it, vi } from 'vitest';

import type { IStep } from '@chainlit/react-client';

import { Messages } from '@/components/chat/Messages';

vi.mock('@/components/i18n', () => ({
  Translator: ({ path, options }: { path: string; options?: any }) => (
    <span>
      {path}
      {options?.count !== undefined ? `:${options.count}` : ''}
    </span>
  )
}));

vi.mock('@/components/chat/Messages/Message/Avatar', () => ({
  MessageAvatar: ({ author }: { author: string }) => (
    <span>{`avatar:${author}`}</span>
  )
}));

vi.mock('@/components/chat/Messages/Message/Content', () => ({
  MessageContent: ({ message }: { message: IStep }) => (
    <div>{`content:${message.output}`}</div>
  )
}));

vi.mock('@/components/chat/Messages/Message/Buttons', () => ({
  MessageButtons: () => null
}));

vi.mock('@/components/chat/Messages/Message/AskActionButtons', () => ({
  AskActionButtons: () => null
}));

vi.mock('@/components/chat/Messages/Message/AskFileButton', () => ({
  AskFileButton: () => null
}));

vi.mock('@/components/chat/Messages/Message/UserMessage', () => ({
  default: ({ children }: any) => <div>{children}</div>
}));

vi.mock('@/components/BlinkingCursor', () => ({
  default: () => <span>loader</span>
}));

vi.mock('@/components/artifacts/ArtifactCard', () => ({
  default: ({ aid }: { aid: string }) => <div>{`card:${aid}`}</div>
}));

vi.mock('@/components/chat/Messages/Message/Buttons', () => ({
  MessageButtons: ({ message, run }: { message: IStep; run?: IStep }) =>
    run ? <span>{`tools:${message.output}`}</span> : null
}));

vi.mock('hooks/useLayoutMaxWidth', () => ({
  useLayoutMaxWidth: () => '48rem'
}));

/**
 * The quick search ends its turn with the card, the reply in words, and the
 * app's next step as a message of its own -- only a button. Copy and the
 * thumbs judge the reply: they hang under the words, not beside the button.
 */

let stepId = 0;

const makeStep = (partial: Partial<IStep>): IStep => ({
  id: `step-${stepId++}`,
  name: 'PANDAPOISK',
  type: 'assistant_message',
  threadId: 't1',
  input: '',
  output: '',
  createdAt: '2026-12-23T00:00:00',
  start: '2026-12-23T00:00:00',
  end: '2026-12-23T00:00:01',
  steps: [],
  ...partial
});

describe('a turn that ends with a button-only message', () => {
  it('scores the reply in words, not the button message', () => {
    const run = makeStep({
      name: 'on_message',
      type: 'run',
      steps: [
        makeStep({ artifact: 'A1' }),
        makeStep({ output: 'Нашёл 20 карточек.' }),
        makeStep({ output: '' })
      ]
    });
    render(
      <MessageContext.Provider
        value={{ ...defaultMessageContext, cot: 'full', loading: false }}
      >
        <Messages
          messages={[run]}
          elements={[]}
          actions={[]}
          indent={0}
          isRunning={false}
        />
      </MessageContext.Provider>
    );

    expect(screen.getAllByText(/^tools:/).map((n) => n.textContent)).toEqual([
      'tools:Нашёл 20 карточек.'
    ]);
  });
});
