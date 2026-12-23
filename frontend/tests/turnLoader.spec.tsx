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

vi.mock('hooks/useLayoutMaxWidth', () => ({
  useLayoutMaxWidth: () => '48rem'
}));

/**
 * An artifact's card stands inside the turn's run (it is the turn's result),
 * but it is born "running", when the work starts -- before anything is said.
 * Counted as the turn's answer it put the turn's loader out at once, and in
 * compact mode switched "Using…" off while the tool still ran.
 */

let stepId = 0;

const makeStep = (partial: Partial<IStep>): IStep => ({
  id: `step-${stepId++}`,
  name: 'step',
  type: 'tool',
  threadId: 't1',
  input: '',
  output: '',
  createdAt: '2026-12-23T00:00:00',
  start: '2026-12-23T00:00:00',
  steps: [],
  ...partial
});

const card = (aid: string): IStep =>
  makeStep({ type: 'assistant_message', name: 'PANDAPOISK', artifact: aid });

const renderTurn = (messages: IStep[], cotDisplay: 'full' | 'compact') =>
  render(
    <MessageContext.Provider
      value={{
        ...defaultMessageContext,
        cot: 'full',
        cotDisplay,
        loading: true,
        showStepDetails: true
      }}
    >
      <Messages
        messages={messages}
        elements={[]}
        actions={[]}
        indent={0}
        isRunning={true}
      />
    </MessageContext.Provider>
  );

describe('a card in a running turn', () => {
  it('keeps the turn loader on: a card is not an answer', () => {
    const run = makeStep({
      name: 'on_message',
      type: 'run',
      steps: [card('A1')]
    });
    renderTurn([run], 'full');

    expect(screen.getByText('card:A1')).toBeInTheDocument();
    expect(screen.getByText('loader')).toBeInTheDocument();
  });

  it('keeps "Using" on while the tool that drew the card still runs', () => {
    const done = makeStep({
      name: 'ls',
      type: 'tool',
      input: '{}',
      output: 'ok',
      end: '2026-12-23T00:00:01'
    });
    const tool = makeStep({
      name: 'search',
      type: 'tool',
      input: '{}',
      steps: [card('A1')]
    });
    const run = makeStep({
      name: 'on_message',
      type: 'run',
      steps: [done, tool]
    });
    renderTurn([run], 'compact');

    expect(screen.getByText('chat.messages.status.using')).toBeInTheDocument();
  });
});
