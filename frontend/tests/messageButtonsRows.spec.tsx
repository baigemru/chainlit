import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { IAction, IStep } from '@chainlit/react-client';

import { MessageButtons } from '@/components/chat/Messages/Message/Buttons';

vi.mock('@chainlit/react-client', () => ({
  useConfig: () => ({ config: {} }),
  useChatMessages: () => ({ firstInteraction: undefined })
}));
vi.mock('@/components/CopyButton', () => ({
  default: () => <button data-testid="copy" />
}));
vi.mock('@/components/chat/Messages/Message/Buttons/FeedbackButtons', () => ({
  FeedbackButtons: () => <button data-testid="thumbs" />
}));
vi.mock('@/components/chat/Messages/Message/Buttons/Actions', () => ({
  default: ({ actions }: { actions: IAction[] }) => (
    <div data-testid="actions">
      {actions.map((a) => (
        <button key={a.id}>{a.label}</button>
      ))}
    </div>
  )
}));

const message = {
  id: 'm1',
  type: 'assistant_message',
  output: 'Нашёл 20 карточек.'
} as IStep;
const run = { id: 'r1', type: 'run' } as IStep;
const action = {
  id: 'a1',
  name: 'analyze',
  label: 'Разобрать',
  forId: 'm1'
} as IAction;

describe('the buttons under a message', () => {
  it('stand on their own row, never beside copy and the thumbs', () => {
    render(<MessageButtons message={message} actions={[action]} run={run} />);

    const tools = screen.getByTestId('message-tools');
    expect(tools).toContainElement(screen.getByTestId('copy'));
    expect(tools).toContainElement(screen.getByTestId('thumbs'));
    expect(tools).not.toContainElement(screen.getByTestId('actions'));
  });

  it('a message that is only a button shows no copy and no thumbs', () => {
    render(
      <MessageButtons message={{ ...message, output: '' }} actions={[action]} />
    );

    expect(screen.getByTestId('actions')).toBeTruthy();
    expect(screen.queryByTestId('message-tools')).toBeNull();
  });
});
